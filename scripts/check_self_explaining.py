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

_EXCLUDED = (
    ".git .venv __pycache__ .pytest_cache .ruff_cache plans executions docs holon-knowledge"
    " holon-config tmp scratch build dist venv env ENV .sandbox .holon .holon-cache"
)
EXCLUDED_DIRS = frozenset(_EXCLUDED.split())

ALLOWED_PYTHON_COMMENT_PREFIXES = tuple(
    "# noqa|# type: ignore|# pragma: no cover|# pyright:|# mypy:|# -*-|# vim:|# SPDX-License-Identifier:|# why: ".split(  # noqa: SIM905
        "|"
    )
)

ALLOWED_BUILD_DIRECTIVE_PREFIXES = tuple(
    "# syntax=|# escape=|# check=|# shellcheck |# -*-|# vim:|# SPDX-License-Identifier:".split("|")  # noqa: SIM905
)
ALLOWED_COMMENT_PREFIXES = (*ALLOWED_BUILD_DIRECTIVE_PREFIXES, "# why: ")
YAML_BLOCK_SCALAR_MARKERS = frozenset({"|", "|-", "|+", ">", ">-", ">+"})


def _is_allowed_comment(text: str, line_no: int, prefixes: tuple[str, ...]) -> bool:
    return (line_no == 1 and text.startswith("#!")) or text.startswith(prefixes)


def _walk_files(root: Path) -> Iterator[tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _discover_python_files(root: Path | None = None) -> tuple[str, ...]:
    base = root or REPO_ROOT
    return tuple(sorted(rel for path, rel in _walk_files(base) if path.suffix == ".py"))


def _is_build_or_shell_file(path: Path) -> bool:
    names = path.name
    return names.startswith(("Makefile", "Dockerfile")) or path.suffix in {".mk", ".sh"} or names == "docker-bake.hcl"


def _discover_build_and_shell_files(root: Path | None = None) -> tuple[str, ...]:
    base = root or REPO_ROOT
    return tuple(sorted(rel for path, rel in _walk_files(base) if _is_build_or_shell_file(path)))


def _discover_github_yaml_files(root: Path | None = None) -> tuple[str, ...]:
    base = root or REPO_ROOT
    dirs = (base / ".github" / "workflows", base / ".github" / "actions")
    found = [p for d in dirs if d.exists() for p in d.rglob("*") if p.is_file() and p.suffix in {".yml", ".yaml"}]
    return tuple(sorted(p.relative_to(base).as_posix() for p in found))


def _discover_toml_files(root: Path | None = None) -> tuple[str, ...]:
    base = root or REPO_ROOT
    return tuple(sorted(rel for path, rel in _walk_files(base) if path.suffix == ".toml"))


def _find_python_docstring_violations(source: str, rel_path: str) -> list[str]:
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        return [f"{rel_path}:{exc.lineno or 1}: SyntaxError: {exc.msg}"]
    return [
        f"{rel_path}:{getattr(node, 'lineno', 1)}: docstring on {type(node).__name__}"
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and ast.get_docstring(node, clean=False) is not None
    ]


def _find_python_comment_violations(source: str, rel_path: str) -> list[str]:
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, tokenize.TokenError) as exc:
        return [f"{rel_path}: tokenize error: {exc}"]
    return [
        f"{rel_path}:{token.start[0]}: disallowed comment: {token.string}"
        for token in tokens
        if token.type == tokenize.COMMENT
        and not _is_allowed_comment(token.string, token.start[0], ALLOWED_PYTHON_COMMENT_PREFIXES)
    ]


def _find_build_comment_violations(source: str, rel_path: str) -> list[str]:
    return [
        f"{rel_path}:{line_no}: disallowed comment: {stripped}"
        for line_no, line in enumerate(source.splitlines(), start=1)
        if (stripped := line.lstrip()).startswith(("#", "//", "/*"))
        and not _is_allowed_comment(stripped, line_no, ALLOWED_COMMENT_PREFIXES)
    ]


def _find_inline_comment(line: str) -> str | None:
    in_single = in_double = escaped = False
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


def _line_comment_violations(line_no: int, line: str, rel_path: str) -> list[str]:
    stripped = line.lstrip()
    if stripped.startswith("#") and not _is_allowed_comment(stripped, line_no, ALLOWED_COMMENT_PREFIXES):
        return [f"{rel_path}:{line_no}: disallowed comment: {stripped}"]
    inline = _find_inline_comment(line)
    if inline is not None and not inline.startswith(ALLOWED_COMMENT_PREFIXES):
        return [f"{rel_path}:{line_no}: disallowed inline comment: {inline}"]
    return []


def _find_yaml_comment_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    block_indent: int | None = None
    in_string = False
    for line_no, line in enumerate(source.splitlines(), start=1):
        in_string = in_string if line.count('"""') % 2 == 0 else not in_string
        if in_string:
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if block_indent is not None and stripped and indent <= block_indent:
            block_indent = None
        if stripped.startswith("#"):
            violations.extend(_line_comment_violations(line_no, line, rel_path))
            continue
        if block_indent is not None or not stripped:
            continue
        violations.extend(_line_comment_violations(line_no, line, rel_path))
        inline = _find_inline_comment(line)
        code_part = line[: len(line) - len(inline)] if inline is not None else line
        if ":" in code_part and code_part.rpartition(":")[2].strip() in YAML_BLOCK_SCALAR_MARKERS:
            block_indent = indent
    return violations


def _find_toml_comment_violations(source: str, rel_path: str) -> list[str]:
    in_string = False
    violations: list[str] = []
    for line_no, line in enumerate(source.splitlines(), start=1):
        in_string = in_string if line.count('"""') % 2 == 0 else not in_string
        if not in_string:
            violations.extend(_line_comment_violations(line_no, line, rel_path))
    return violations


def collect_violations(root: Path | None = None) -> list[str]:
    base = root or REPO_ROOT
    found: list[str] = []
    for rel_path in _discover_python_files(base):
        source = (base / rel_path).read_text(encoding="utf-8")
        found.extend(_find_python_docstring_violations(source, rel_path))
        found.extend(_find_python_comment_violations(source, rel_path))
    for scanner, discover in (
        (_find_build_comment_violations, _discover_build_and_shell_files),
        (_find_yaml_comment_violations, _discover_github_yaml_files),
        (_find_toml_comment_violations, _discover_toml_files),
    ):
        for rel_path in discover(base):
            found.extend(scanner((base / rel_path).read_text(encoding="utf-8"), rel_path))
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
