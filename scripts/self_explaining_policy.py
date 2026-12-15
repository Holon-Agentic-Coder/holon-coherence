from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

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

ALLOWED_OWN_LINE_COMMENT_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

ALLOWED_INLINE_COMMENT_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

YAML_BLOCK_SCALAR_MARKERS = frozenset({"|", "|-", "|+", ">", ">-", ">+"})


def _walk_repo_files(root: Path = REPO_ROOT) -> Iterator[tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        base = Path(dirpath)
        for filename in sorted(filenames):
            path = base / filename
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _discover_python_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    python_files = [rel for path, rel in _walk_repo_files(root) if path.suffix == ".py"]
    return tuple(sorted(python_files))


def _is_build_or_shell_file(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("Makefile")
        or name.startswith("Dockerfile")
        or path.suffix in {".mk", ".sh"}
        or name == "docker-bake.hcl"
    )


def _discover_build_and_shell_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    build_files = [rel for path, rel in _walk_repo_files(root) if _is_build_or_shell_file(path)]
    return tuple(sorted(build_files))


def _discover_github_yaml_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    discovered: list[str] = []
    for subdir in (root / ".github" / "workflows", root / ".github" / "actions"):
        if not subdir.exists():
            continue
        for path in subdir.rglob("*"):
            if path.is_file() and path.suffix in {".yml", ".yaml"}:
                discovered.append(path.relative_to(root).as_posix())
    return tuple(sorted(discovered))


def _discover_toml_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    toml_files = [rel for path, rel in _walk_repo_files(root) if path.suffix == ".toml"]
    return tuple(sorted(toml_files))


def _find_inline_comment(line: str) -> str | None:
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


def _is_allowed_own_line_comment(stripped: str, line_no: int) -> bool:
    if line_no == 1 and stripped.startswith("#!"):
        return True
    return stripped.startswith(ALLOWED_OWN_LINE_COMMENT_PREFIXES)


def _scan_toml_line(line: str) -> tuple[str | None, str | None]:
    index = 0
    length = len(line)
    while index < length:
        ch = line[index]
        triple = line[index : index + 3]
        if triple in {'"""', "'''"}:
            close = line.find(triple, index + 3)
            if close == -1:
                return None, triple
            index = close + 3
            continue
        if ch == "#":
            return line[index:], None
        if ch in {'"', "'"}:
            index += 1
            while index < length:
                if line[index] == "\\":
                    index += 2
                    continue
                if line[index] == ch:
                    index += 1
                    break
                index += 1
            continue
        index += 1
    return None, None


def _find_toml_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    multiline: str | None = None
    for line_no, line in enumerate(source.splitlines(), start=1):
        if multiline is not None:
            end = line.find(multiline)
            if end != -1:
                trailing = line[end + len(multiline or "") :]
                multiline = None
                inline = _find_inline_comment(trailing)
                if inline is not None and not inline.startswith(ALLOWED_INLINE_COMMENT_PREFIXES):
                    violations.append(f"{rel_path}:{line_no}: disallowed inline comment: {inline}")
            continue
        stripped = line.lstrip()
        if stripped.startswith("#"):
            if not _is_allowed_own_line_comment(stripped, line_no):
                violations.append(f"{rel_path}:{line_no}: disallowed comment: {stripped}")
            continue
        inline, opened = _scan_toml_line(line)
        if opened is not None:
            multiline = opened
        if inline is not None and not inline.startswith(ALLOWED_INLINE_COMMENT_PREFIXES):
            violations.append(f"{rel_path}:{line_no}: disallowed inline comment: {inline}")
    return violations
