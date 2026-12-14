#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path, PurePosixPath

EXCLUDED_TOP_LEVEL = frozenset({"docs", "plans", "executions", "holon-knowledge"})
MACHINE_PREFIXES = ("# why: ", "# noqa", "# type:", "# pragma:", "# fmt:", "# shellcheck", "# syntax=")
SHELL_SHEBANG = re.compile(r"^#![^\n]*\b(ba)?sh\b")
WORKFLOW_PREFIX = ".github/workflows/"
LINE_SUFFIXES = {".sh", ".bash", ".toml", ".mak", ".mk"}
YAML_SUFFIXES = {".yml", ".yaml"}

Finding = tuple[int, str]


def is_allowed_comment(comment: str, lineno: int) -> bool:
    text = comment.strip()
    if text.startswith("# why:"):
        return True
    if text.startswith("#!") and lineno == 1:
        return True
    if lineno <= 2 and text.startswith(("# coding:", "# -*- coding:")):
        return True
    return text.startswith(MACHINE_PREFIXES)


def _docstring_lines(tree: ast.Module) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            lines.append(first.lineno)
    return sorted(lines)


def _comment_tokens(text: str) -> list[tuple[int, str]]:
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return [(token.start[0], token.string) for token in tokens if token.type == tokenize.COMMENT]


def check_python(text: str) -> list[Finding]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [(1, "unparseable")]
    findings: list[Finding] = [(lineno, "docstring") for lineno in _docstring_lines(tree)]
    tokens = _comment_tokens(text)
    findings += [(lineno, "comment") for lineno, comment in tokens if not is_allowed_comment(comment, lineno)]
    return sorted(findings)


def _line_comment(line: str) -> str | None:
    quote = ""
    escaped = False
    for index, char in enumerate(line):
        if quote:
            if escaped:
                escaped = False
                continue
            if char == "\\" and quote != "'":
                escaped = True
                continue
            if char == quote:
                quote = ""
        elif char in "'\"`":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[index:]
    return None


def check_line_based(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        comment = _line_comment(line)
        if comment is not None and not is_allowed_comment(comment, lineno):
            findings.append((lineno, "comment"))
    return findings


def _classify(rel: str) -> str | None:
    path = PurePosixPath(rel)
    name = path.name
    if path.suffix == ".py":
        return "python"
    if path.suffix in LINE_SUFFIXES or name == "Makefile" or name.startswith("Dockerfile"):
        return "line"
    if path.suffix in YAML_SUFFIXES and rel.startswith(WORKFLOW_PREFIX):
        return "line"
    return None


def _shebang_kind(path: Path) -> str | None:
    if path.suffix:
        return None
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            first_line = handle.readline()
    except OSError:
        return None
    return "line" if SHELL_SHEBANG.match(first_line) else None


def tracked_files(root: Path) -> list[str]:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True)
    return [rel for rel in result.stdout.decode().split("\0") if rel and rel.split("/", 1)[0] not in EXCLUDED_TOP_LEVEL]


def scan(root: Path) -> list[tuple[str, list[Finding]]]:
    results: list[tuple[str, list[Finding]]] = []
    for rel in tracked_files(root):
        path = root / rel
        kind = _classify(rel) or _shebang_kind(path)
        if kind is None or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        findings = check_python(text) if kind == "python" else check_line_based(text)
        if findings:
            results.append((rel, findings))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    root = Path(parser.parse_args(argv).root).resolve()
    try:
        results = scan(root)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode(errors="replace").strip() or "git ls-files failed"
        print(f"error: {detail}", file=sys.stderr)
        return 2
    for rel, findings in results:
        for lineno, kind in findings:
            print(f"{rel}:{lineno}: {kind}", file=sys.stderr)
    return 1 if results else 0


if __name__ == "__main__":
    sys.exit(main())
