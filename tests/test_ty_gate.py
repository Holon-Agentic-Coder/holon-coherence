import tomllib
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


@cache
def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _ty() -> dict[str, Any]:
    ty: dict[str, Any] = _pyproject()["tool"]["ty"]
    return ty


def _tasks() -> dict[str, str]:
    tasks: dict[str, str] = _pyproject()["tool"]["taskipy"]["tasks"]
    return tasks


def _workflow_steps() -> dict[str, dict[str, str]]:
    steps: dict[str, dict[str, str]] = {}
    name = ""
    for line in (ROOT / ".github/workflows/test-hygiene.yml").read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("- name:"):
            name = stripped.removeprefix("- name:").strip()
            steps[name] = {}
        elif name:
            for key in ("run:", "if:"):
                if stripped.startswith(key):
                    steps[name][key.removesuffix(":")] = stripped.removeprefix(key).strip()
    return steps


def test_ty_is_pinned_exactly_in_dev_group() -> None:
    pins = [d for d in _pyproject()["dependency-groups"]["dev"] if d.startswith("ty")]
    assert pins == ["ty==1.4.0"]


def test_ty_environment_matches_mypy_python_version() -> None:
    assert _ty()["environment"]["python-version"] == _pyproject()["tool"]["mypy"]["python_version"]


def test_ty_src_include_matches_mypy_files() -> None:
    assert _ty()["src"]["include"] == _pyproject()["tool"]["mypy"]["files"]


def test_ty_treats_warnings_as_errors() -> None:
    assert _ty()["terminal"]["error-on-warning"] is True


def test_ty_has_exactly_one_documented_override_and_no_rule_table() -> None:
    overrides = _ty().get("overrides", [])
    assert len(overrides) == 1
    assert overrides[0]["include"] == ["src/holon_coherence/hybrid_cache.py"]
    assert overrides[0]["rules"]["deprecated"] == "ignore"
    assert "rules" not in _ty()


def test_typecheck_task_unchanged_and_ty_task_present() -> None:
    tasks = _tasks()
    assert tasks["typecheck"] == "mypy"
    assert tasks["typecheck-ty"] == "ty check"


def test_makefile_lint_recipe_runs_ty_after_typecheck() -> None:
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile[makefile.index("\nlint:") :].split("\n\n", 1)[0]
    assert "uv run task typecheck &&" in recipe
    assert recipe.index("uv run task typecheck-ty") > recipe.index("uv run task typecheck &&")


def test_hygiene_workflow_runs_ty_step_directly_after_mypy_step() -> None:
    steps = _workflow_steps()
    names = list(steps)
    assert names.index("Type check with ty") == names.index("Type check with mypy") + 1
    assert steps["Type check with ty"]["run"] == "uv run task typecheck-ty"
    assert steps["Type check with ty"]["if"] == steps["Type check with mypy"]["if"]
