import tomllib
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE_CEILING = 9


@cache
def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _mypy() -> dict[str, Any]:
    return _pyproject()["tool"]["mypy"]


def _tasks() -> dict[str, str]:
    return _pyproject()["tool"]["taskipy"]["tasks"]


def _workflow_steps() -> dict[str, str]:
    steps: dict[str, str] = {}
    name = ""
    for line in (ROOT / ".github/workflows/test-hygiene.yml").read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("- name:"):
            name = stripped.removeprefix("- name:").strip()
            steps[name] = ""
        elif name and stripped.startswith("run:"):
            steps[name] = stripped.removeprefix("run:").strip()
    return steps


def _baseline() -> list[str]:
    overrides = [o for o in _mypy().get("overrides", []) if o.get("ignore_errors") is True]
    assert len(overrides) == 1
    return list(overrides[0]["module"])


def test_mypy_is_pinned_exactly_in_dev_group() -> None:
    pins = [d for d in _pyproject()["dependency-groups"]["dev"] if d.startswith("mypy")]
    assert len(pins) == 1
    assert "==" in pins[0]


def test_mypy_table_checks_src_and_tests() -> None:
    mypy = _mypy()
    assert mypy["python_version"] == "3.13"
    assert mypy["ignore_missing_imports"] is True
    assert mypy["mypy_path"] == "src"
    assert mypy["explicit_package_bases"] is True
    assert mypy["files"] == ["src", "tests"]


def test_lint_task_does_not_invoke_mypy() -> None:
    assert "mypy" not in _tasks()["lint"]


def test_typecheck_task_runs_mypy() -> None:
    assert _tasks()["typecheck"] == "mypy"


def test_hygiene_workflow_type_checks_after_lint() -> None:
    steps = _workflow_steps()
    names = list(steps)
    assert names.index("Type check with mypy") > names.index("Lint with Ruff")
    assert steps["Type check with mypy"] == "uv run task typecheck"
    assert steps["Lint with Ruff"] == "uv run task lint"


def test_makefile_lint_recipe_runs_typecheck() -> None:
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile[makefile.index("\nlint:") :].split("\n\n", 1)[0]
    assert "uv run task typecheck" in recipe


def test_exactly_one_ignore_errors_override() -> None:
    flagged = [o for o in _mypy().get("overrides", []) if o.get("ignore_errors") is True]
    assert len(flagged) == 1


def test_baseline_is_bounded_sorted_unique() -> None:
    modules = _baseline()
    assert len(modules) <= BASELINE_CEILING
    assert modules == sorted(set(modules))


def test_baseline_names_only_tests_and_scripts() -> None:
    assert all(m.startswith(("tests.", "scripts.")) for m in _baseline())


def test_baseline_modules_exist() -> None:
    missing = []
    for name in _baseline():
        rel = ROOT / Path(*name.split("."))
        if not (rel.with_suffix(".py").is_file() or rel.is_dir()):
            missing.append(name)
    assert missing == []
