from __future__ import annotations

import ast
import io
import os
import tokenize
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "plans",
        "executions",
        "docs",
        "holon-knowledge",
        "holon-config",
        "tmp",
        "scratch",
        "build",
        "dist",
        "venv",
        "env",
        "ENV",
        ".sandbox",
        ".holon",
        ".holon-cache",
    }
)

ALLOWED_PYTHON_COMMENT_PREFIXES = (
    "# noqa",
    "# type: ignore",
    "# pragma: no cover",
    "# pyright:",
    "# mypy:",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

ALLOWED_BUILD_DIRECTIVE_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
)

ALLOWED_OWN_LINE_COMMENT_PREFIXES = (*ALLOWED_BUILD_DIRECTIVE_PREFIXES, "# why: ")

ALLOWED_YAML_INLINE_COMMENT_PREFIXES = (*ALLOWED_BUILD_DIRECTIVE_PREFIXES, "# why: ")

YAML_BLOCK_SCALAR_MARKERS = frozenset({"|", "|-", "|+", ">", ">-", ">+"})


def _walk_repo_files() -> Iterator[tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        base = Path(dirpath)
        for filename in sorted(filenames):
            path = base / filename
            if path.is_file():
                yield path, path.relative_to(REPO_ROOT).as_posix()


def _discover_python_files() -> tuple[str, ...]:
    return tuple(sorted(rel for path, rel in _walk_repo_files() if path.suffix == ".py"))


def _is_build_or_shell_file(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("Makefile")
        or name.startswith("Dockerfile")
        or path.suffix in {".mk", ".sh"}
        or name == "docker-bake.hcl"
    )


def _discover_build_and_shell_files() -> tuple[str, ...]:
    return tuple(sorted(rel for path, rel in _walk_repo_files() if _is_build_or_shell_file(path)))


def _discover_github_yaml_files() -> tuple[str, ...]:
    discovered: list[str] = []
    for subdir in (REPO_ROOT / ".github" / "workflows", REPO_ROOT / ".github" / "actions"):
        if not subdir.exists():
            continue
        for path in subdir.rglob("*"):
            if path.is_file() and path.suffix in {".yml", ".yaml"}:
                discovered.append(path.relative_to(REPO_ROOT).as_posix())
    return tuple(sorted(discovered))


def _find_python_docstring_violations(source: str, rel_path: str) -> list[str]:
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and ast.get_docstring(node, clean=False) is not None
        ):
            lineno = getattr(node, "lineno", 1)
            violations.append(f"{rel_path}:{lineno}: docstring on {type(node).__name__}")
    return violations


def _is_allowed_python_comment(comment: str, line_no: int) -> bool:
    if line_no == 1 and comment.startswith("#!"):
        return True
    return comment.startswith(ALLOWED_PYTHON_COMMENT_PREFIXES)


def _find_python_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        if not _is_allowed_python_comment(token.string, token.start[0]):
            violations.append(f"{rel_path}:{token.start[0]}: disallowed comment: {token.string}")
    return violations


def _is_allowed_own_line_comment(stripped: str, line_no: int) -> bool:
    if line_no == 1 and stripped.startswith("#!"):
        return True
    return stripped.startswith(ALLOWED_OWN_LINE_COMMENT_PREFIXES)


def _find_build_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    for line_no, line in enumerate(source.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith(("#", "//", "/*")) and not _is_allowed_own_line_comment(stripped, line_no):
            violations.append(f"{rel_path}:{line_no}: disallowed comment: {stripped}")
    return violations


def _find_yaml_inline_comment(line: str) -> str | None:
    in_single = False
    in_double = False
    escaped = False
    for index, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and index > 0 and line[index - 1].isspace():
            return line[index:]
    return None


def _starts_yaml_block_scalar(code_part: str) -> bool:
    if ":" not in code_part:
        return False
    return code_part.rpartition(":")[2].strip() in YAML_BLOCK_SCALAR_MARKERS


def _find_yaml_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    block_indent: int | None = None
    for line_no, line in enumerate(source.splitlines(), start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if block_indent is not None and stripped and indent <= block_indent:
            block_indent = None
        if stripped.startswith("#"):
            if not _is_allowed_own_line_comment(stripped, line_no):
                violations.append(f"{rel_path}:{line_no}: disallowed comment: {stripped}")
            continue
        if block_indent is not None or not stripped:
            continue
        inline = _find_yaml_inline_comment(line)
        if inline is not None and not inline.startswith(ALLOWED_YAML_INLINE_COMMENT_PREFIXES):
            violations.append(f"{rel_path}:{line_no}: disallowed inline comment: {inline}")
        code_part = line[: len(line) - len(inline)] if inline is not None else line
        if _starts_yaml_block_scalar(code_part):
            block_indent = indent
    return violations


def test_repo_discovery_finds_expected_code_categories() -> None:
    python_files = _discover_python_files()
    build_files = _discover_build_and_shell_files()
    yaml_files = _discover_github_yaml_files()

    assert python_files
    assert "tests/test_repo_self_doc.py" in python_files

    assert build_files
    assert {"Makefile", "Dockerfile", "build_image.sh"}.issubset(set(build_files))

    assert yaml_files
    assert {
        ".github/actions/ci-timing-gate/action.yml",
        ".github/workflows/make.yml",
        ".github/workflows/test-integration.yml",
    }.issubset(set(yaml_files))


@pytest.mark.parametrize("rel_path", _discover_python_files())
def test_python_file_has_no_docstrings_or_disallowed_comments(rel_path: str) -> None:
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    violations = _find_python_docstring_violations(source, rel_path) + _find_python_comment_violations(source, rel_path)
    assert violations == [], "\n".join(violations)


@pytest.mark.parametrize("rel_path", _discover_build_and_shell_files())
def test_build_or_shell_file_has_no_disallowed_comments(rel_path: str) -> None:
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    violations = _find_build_comment_violations(source, rel_path)
    assert violations == [], "\n".join(violations)


@pytest.mark.parametrize("rel_path", _discover_github_yaml_files())
def test_github_yaml_file_has_no_disallowed_comments(rel_path: str) -> None:
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    violations = _find_yaml_comment_violations(source, rel_path)
    assert violations == [], "\n".join(violations)


def test_self_doc_classifiers_detect_violations_and_allow_pragmas() -> None:
    py_bad = (
        '"""module doc"""\ndef f():\n    """fn doc"""\n    x = 1  # explanatory\n    #! not line 1\n'
        "    w = 3  # whyx\n    return x\n"
    )
    assert len(_find_python_docstring_violations(py_bad, "sample.py")) == 2
    assert len(_find_python_comment_violations(py_bad, "sample.py")) == 3

    py_good = (
        "#!/usr/bin/env python3\n"
        "x = '# not a comment'  # noqa: E501\n"
        "y = 1  # type: ignore[assignment]\n"
        "z = 2  # pragma: no cover\n"
        "w = 3  # why: reason\n"
    )
    assert _find_python_docstring_violations(py_good, "ok.py") == []
    assert _find_python_comment_violations(py_good, "ok.py") == []

    build_bad = "# explanatory\n// hcl comment\n/* block */\n"
    assert len(_find_build_comment_violations(build_bad, "build.sh")) == 3

    build_good = (
        "#!/usr/bin/env bash\n"
        "# syntax=docker/dockerfile:1\n"
        "# shellcheck disable=SC2086\n"
        'if [ "$#" -gt 0 ]; then echo "${epoch#*.}" $((10#${usec:0:3})); fi\n'
    )
    assert _find_build_comment_violations(build_good, "build.sh") == []

    yaml_bad = (
        "# header comment\n"
        "permissions:\n"
        "  actions: read # inline comment\n"
        "  contents: read # whyv7\n"
        "steps:\n"
        "  - run: |\n"
        "      # shell comment\n"
        "      echo ok\n"
    )
    assert len(_find_yaml_comment_violations(yaml_bad, "wf.yml")) == 4

    yaml_good = 'name: "CI # literal"\nsteps:\n  - run: |\n      if [ "$#" -eq 0 ]; then echo "ok # literal"; fi\n'
    assert _find_yaml_comment_violations(yaml_good, "wf.yml") == []

    yaml_pinned = "steps:\n  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # why: v7\n"
    assert _find_yaml_comment_violations(yaml_pinned, "wf.yml") == []


def test_own_line_why_in_makefile() -> None:
    makefile_good = "# why: the image tag is pinned upstream\nall:\n\techo ok\n"
    assert _find_build_comment_violations(makefile_good, "Makefile") == []
    assert _find_build_comment_violations(makefile_good, "config/config.mk") == []
    assert len(_find_build_comment_violations("# builds everything\nall:\n", "Makefile")) == 1


def test_own_line_why_in_dockerfile() -> None:
    dockerfile_good = "# syntax=docker/dockerfile:1\n# why: pip needs the build toolchain\nFROM python:3.12\n"
    assert _find_build_comment_violations(dockerfile_good, "Dockerfile") == []
    assert len(_find_build_comment_violations("FROM python:3.12\n# install dependencies\n", "Dockerfile")) == 1


def test_own_line_why_in_shell_script() -> None:
    shell_good = (
        "#!/usr/bin/env bash\n# why: buildx is absent on older hosts\n  # why: indented reason\ndocker build .\n"
    )
    assert _find_build_comment_violations(shell_good, "build.sh") == []
    assert len(_find_build_comment_violations("#!/usr/bin/env bash\n# build the image\n", "build.sh")) == 1

    bake_good = '# why: target is fixed by the registry\ntarget "x" {}\n'
    assert _find_build_comment_violations(bake_good, "docker-bake.hcl") == []
    assert len(_find_build_comment_violations("// why: x\n", "docker-bake.hcl")) == 1


def test_own_line_why_in_github_yaml() -> None:
    yaml_good = (
        "on: push # why: reason\n"
        "jobs:\n"
        "  # why: one job keeps the gate cheap\n"
        "  test:\n"
        "    steps:\n"
        "      - run: |\n"
        "          # why: the cache dir must exist first\n"
        "          mkdir -p .cache\n"
    )
    assert _find_yaml_comment_violations(yaml_good, ".github/workflows/wf.yml") == []
    assert _find_yaml_comment_violations(yaml_good, ".github/actions/x/action.yml") == []

    assert len(_find_yaml_comment_violations("jobs:\n  # run the tests\n  test: {}\n", "wf.yml")) == 1
    block_bad = "steps:\n  - run: |\n      # explain the step\n      echo ok\n"
    assert len(_find_yaml_comment_violations(block_bad, "wf.yml")) == 1


@pytest.mark.parametrize("bad", ["# whyx reason", "# why:x", "# why:", "#why: x"])
def test_own_line_why_prefix_stays_strict(bad: str) -> None:
    assert len(_find_build_comment_violations(f"{bad}\n", "Makefile")) == 1
    assert len(_find_yaml_comment_violations(f"on: push\n{bad}\n", "wf.yml")) == 1


def test_repo_self_doc_is_the_sole_self_doc_test_file() -> None:
    self_doc_tests = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "tests").rglob("*_self_doc.py")
        if path.is_file()
    )
    assert self_doc_tests == ["tests/test_repo_self_doc.py"]


NON_WHY_PYTHON_COMMENT_PREFIXES = frozenset({"# noqa", "# type: ignore", "# pragma: no cover", "# pyright:", "# mypy:"})
WHY_PYTHON_COMMENT_PREFIX = "# why: "
ALLOWLIST_SCAN_ROOTS = ("tests/", "scripts/")
SELF_DOC_GATE_PATH = "tests/test_repo_self_doc.py"


def _string_elements(node: ast.Tuple | ast.List | ast.Set) -> frozenset[str]:
    return frozenset(e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str))


def _find_why_less_comment_allowlists(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    for node in ast.walk(ast.parse(source, filename=rel_path)):
        if not isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            continue
        strings = _string_elements(node)
        if strings & NON_WHY_PYTHON_COMMENT_PREFIXES and WHY_PYTHON_COMMENT_PREFIX not in strings:
            violations.append(f"{rel_path}:{node.lineno}")
    return violations


def _discover_allowlist_scan_files() -> tuple[str, ...]:
    return tuple(
        rel for rel in _discover_python_files() if rel.startswith(ALLOWLIST_SCAN_ROOTS) and rel != SELF_DOC_GATE_PATH
    )


def test_no_comment_allowlist_outside_the_gate_omits_why() -> None:
    scan_files = _discover_allowlist_scan_files()
    assert "tests/test_metrics_aggregation.py" in scan_files
    violations = [
        violation
        for rel_path in scan_files
        for violation in _find_why_less_comment_allowlists((REPO_ROOT / rel_path).read_text(encoding="utf-8"), rel_path)
    ]
    assert violations == [], "\n".join(violations)


def test_why_less_comment_allowlist_detector() -> None:
    assert _find_why_less_comment_allowlists('A = ("# noqa", "# pragma: no cover")\n', "a.py") == ["a.py:1"]
    assert _find_why_less_comment_allowlists('A = ("# noqa", "# pragma: no cover", "# why: ")\n', "a.py") == []
    assert _find_why_less_comment_allowlists('A = ("a", "b")\n', "a.py") == []
    assert _find_why_less_comment_allowlists('A = "# why: "\n', "a.py") == []
    assert _find_why_less_comment_allowlists('A = 1\nB = frozenset(["# mypy:"])\n', "a.py") == ["a.py:2"]
    assert _find_why_less_comment_allowlists('A = {"# type: ignore", "# pyright:"}\n', "a.py") == ["a.py:1"]
    assert _find_why_less_comment_allowlists('A = ["x  # noqa: C901\\n"]\n', "a.py") == []
