#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import io
import os
import sys
import tokenize
from collections.abc import Iterator, Sequence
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
ALLOWED_INLINE_COMMENT_PREFIXES = (*ALLOWED_BUILD_DIRECTIVE_PREFIXES, "# why: ")
YAML_BLOCK_SCALAR_MARKERS = frozenset({"|", "|-", "|+", ">", ">-", ">+"})


def _root_or(default: Path | None) -> Path:
    if default is None:
        return REPO_ROOT
    return default


def _walk_files(root: Path) -> Iterator[tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _discover_python_files(root: Path | None = None) -> tuple[str, ...]:
    base = _root_or(root)
    return tuple(sorted(rel for path, rel in _walk_files(base) if path.suffix == ".py"))


def _is_build_or_shell_file(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("Makefile")
        or name.startswith("Dockerfile")
        or path.suffix in {".mk", ".sh"}
        or name == "docker-bake.hcl"
    )


def _discover_build_and_shell_files(root: Path | None = None) -> tuple[str, ...]:
    base = _root_or(root)
    return tuple(sorted(rel for path, rel in _walk_files(base) if _is_build_or_shell_file(path)))


def _discover_github_yaml_files(root: Path | None = None) -> tuple[str, ...]:
    base = _root_or(root)
    discovered: list[str] = []
    for subdir in (base / ".github" / "workflows", base / ".github" / "actions"):
        if not subdir.exists():
            continue
        for path in subdir.rglob("*"):
            if path.is_file() and path.suffix in {".yml", ".yaml"}:
                discovered.append(path.relative_to(base).as_posix())
    return tuple(sorted(discovered))


def _discover_toml_files(root: Path | None = None) -> tuple[str, ...]:
    base = _root_or(root)
    return tuple(sorted(rel for path, rel in _walk_files(base) if path.suffix == ".toml"))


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
        inline = _find_inline_comment(line)
        if inline is not None and not inline.startswith(ALLOWED_INLINE_COMMENT_PREFIXES):
            violations.append(f"{rel_path}:{line_no}: disallowed inline comment: {inline}")
        code_part = line[: len(line) - len(inline)] if inline is not None else line
        if _starts_yaml_block_scalar(code_part):
            block_indent = indent
    return violations


def _find_toml_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    for line_no, line in enumerate(source.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            if not _is_allowed_own_line_comment(stripped, line_no):
                violations.append(f"{rel_path}:{line_no}: disallowed comment: {stripped}")
            continue
        inline = _find_inline_comment(line)
        if inline is not None and not inline.startswith(ALLOWED_INLINE_COMMENT_PREFIXES):
            violations.append(f"{rel_path}:{line_no}: disallowed inline comment: {inline}")
    return violations


def collect_violations(root: Path | None = None) -> list[str]:
    base = _root_or(root)
    found: list[str] = []
    for rel_path in _discover_python_files(base):
        source = (base / rel_path).read_text(encoding="utf-8")
        found.extend(_find_python_docstring_violations(source, rel_path))
        found.extend(_find_python_comment_violations(source, rel_path))
    for rel_path in _discover_build_and_shell_files(base):
        source = (base / rel_path).read_text(encoding="utf-8")
        found.extend(_find_build_comment_violations(source, rel_path))
    for rel_path in _discover_github_yaml_files(base):
        source = (base / rel_path).read_text(encoding="utf-8")
        found.extend(_find_yaml_comment_violations(source, rel_path))
    for rel_path in _discover_toml_files(base):
        source = (base / rel_path).read_text(encoding="utf-8")
        found.extend(_find_toml_comment_violations(source, rel_path))
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enforce self-explaining comments across code and config files.")
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    violations = collect_violations(args.root)
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())