import re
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


def _workflow_block() -> dict[str, list[str]]:
    blocks: dict[str, list[str]] = {}
    name = ""
    for line in (ROOT / ".github/workflows/test-hygiene.yml").read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("- name:"):
            name = stripped.removeprefix("- name:").strip()
            blocks[name] = []
        elif name:
            blocks[name].append(stripped)
    return blocks


def _lint_recipe() -> list[str]:
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile[makefile.index("\nlint:") :].split("\n\n", 1)[0]
    return recipe.splitlines()


def test_ty_is_pinned_exactly_in_dev_group() -> None:
    pins = [d for d in _pyproject()["dependency-groups"]["dev"] if d.startswith("ty")]
    assert len(pins) == 1 and re.fullmatch(r"ty==\d+(?:\.\d+)*", pins[0])


def test_ty_environment_pins_python_and_roots() -> None:
    environment: dict[str, Any] = _ty()["environment"]
    assert environment["python-version"] == "3.13"
    assert environment["root"] == ["src", "."]


def test_ty_checks_src_tests_and_scripts() -> None:
    assert _ty()["src"]["include"] == ["src", "tests", "scripts"]


def test_ty_treats_warnings_as_errors() -> None:
    assert _ty()["terminal"]["error-on-warning"] is True


def test_ty_has_exactly_one_scoped_override() -> None:
    overrides = _ty().get("overrides", [])
    assert len(overrides) == 1
    assert overrides[0]["include"] == ["src/holon_coherence/hybrid_cache.py"]
    assert overrides[0]["rules"] == {"deprecated": "ignore"}


def test_ty_has_no_top_level_rules_table() -> None:
    assert "rules" not in _ty()


def test_no_ty_ignore_pragmas_anywhere() -> None:
    # why: concatenated because the scan covers tests/ and would match this file
    marker = "# ty: " + "ignore"
    for directory in ("src", "tests", "scripts"):
        for path in (ROOT / directory).rglob("*.py"):
            assert marker not in path.read_text(encoding="utf-8"), path


def test_typecheck_task_runs_ty() -> None:
    assert _tasks()["typecheck-ty"] == "ty check"


def test_mypy_is_retired_from_pyproject() -> None:
    assert "mypy" not in _pyproject()["tool"]
    assert not any(d.startswith("mypy") for d in _pyproject()["dependency-groups"]["dev"])
    assert "typecheck" not in _tasks()


def test_mypy_absent_from_makefile_and_workflow() -> None:
    makefile = (ROOT / "Makefile").read_text()
    workflow = (ROOT / ".github/workflows/test-hygiene.yml").read_text()
    assert "mypy" not in makefile
    assert "mypy" not in workflow


def test_makefile_lint_recipe_runs_typecheck_ty_right_after_lint() -> None:
    recipe = _lint_recipe()
    lint_lines = [i for i, line in enumerate(recipe) if "uv run task lint &&" in line]
    ty_lines = [i for i, line in enumerate(recipe) if "uv run task typecheck-ty" in line]
    stale_lines = [i for i, line in enumerate(recipe) if "uv run task typecheck" in line and "typecheck-ty" not in line]
    assert len(lint_lines) == 1 and len(ty_lines) == 1 and stale_lines == []
    assert ty_lines[0] == lint_lines[0] + 1


def test_hygiene_workflow_types_with_ty_directly_after_lint() -> None:
    blocks = _workflow_block()
    names = list(blocks)
    assert names.index("Type check with ty") == names.index("Lint with Ruff") + 1
    ty_block = blocks["Type check with ty"]
    assert "run: uv run task typecheck-ty" in ty_block
    if_lines = [line for line in ty_block if line.startswith("if:")]
    assert if_lines and "bookkeeping_gate" in if_lines[0]
