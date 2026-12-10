import tomllib
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


@cache
def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _mypy() -> dict[str, Any]:
    mypy: dict[str, Any] = _pyproject()["tool"]["mypy"]
    return mypy


def _tasks() -> dict[str, str]:
    tasks: dict[str, str] = _pyproject()["tool"]["taskipy"]["tasks"]
    return tasks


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


def test_mypy_is_pinned_exactly_in_dev_group() -> None:
    pins = [d for d in _pyproject()["dependency-groups"]["dev"] if d.startswith("mypy")]
    assert len(pins) == 1
    assert "==" in pins[0]


def test_mypy_table_checks_src_tests_and_scripts() -> None:
    mypy = _mypy()
    assert mypy["python_version"] == "3.13"
    assert mypy["ignore_missing_imports"] is True
    assert mypy["mypy_path"] == "src"
    assert mypy["explicit_package_bases"] is True
    assert mypy["files"] == ["src", "tests", "scripts"]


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


def test_no_mypy_override_ignores_errors() -> None:
    assert [o for o in _mypy().get("overrides", []) if o.get("ignore_errors")] == []
