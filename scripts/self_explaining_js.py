#!/usr/bin/env python3
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ALLOWED_JS_COMMENT_PREFIXES = ("// why: ", "// eslint-disable-")
_REGEX_PREFIX_KEYWORDS = re.compile(r"\b(return|case|typeof|instanceof|in|of|new|delete|void|do|else|yield|await)\s*$")
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)


def _tracked_files(root: Path, pattern: str) -> tuple[str, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", pattern],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return ()
    entries = [rel for rel in result.stdout.split("\0") if rel and (root / rel).is_file()]
    return tuple(sorted(entries))


def _is_regex_position(source: str, index: int) -> bool:
    prefix = source[:index].rstrip()
    if not prefix:
        return True
    last = prefix[-1]
    if last not in "=([{,:;!&|?+-*%~^<>":
        return bool(_REGEX_PREFIX_KEYWORDS.search(prefix))
    return not (last in "+-" and len(prefix) >= 2 and prefix[-2] == last)


def _skip_string(source: str, index: int) -> tuple[int, int]:
    quote = source[index]
    index += 1
    newlines = 0
    while index < len(source):
        ch = source[index]
        if ch == "\\":
            index += 2
            continue
        if ch == quote:
            return index + 1, newlines
        if ch == "\n":
            newlines += 1
        index += 1
    return index, newlines


def _skip_regex(source: str, index: int) -> int:
    index += 1
    in_class = False
    while index < len(source):
        ch = source[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "[":
            in_class = True
            index += 1
            continue
        if ch == "]":
            in_class = False
            index += 1
            continue
        if ch == "/" and not in_class:
            index += 1
            while index < len(source) and source[index].isalpha():
                index += 1
            return index
        index += 1
    return index


def _line_comment(source: str, index: int) -> int:
    end = source.find("\n", index)
    return len(source) if end == -1 else end


def _block_comment(source: str, index: int) -> tuple[int, str, str]:
    end = source.find("*/", index + 2)
    stop = len(source) if end == -1 else end + 2
    return stop, source[index:stop], source[index + 2 : end if end != -1 else None]


def _find_js_comment_violations(source: str, rel_path: str, line_offset: int = 0) -> list[str]:
    violations: list[str] = []
    line = 1
    index = 0
    length = len(source)
    while index < length:
        ch = source[index]
        if ch == "\n":
            line += 1
            index += 1
            continue
        if ch in "\"'`":
            index, newlines = _skip_string(source, index)
            line += newlines
            continue
        if ch == "/" and index + 1 < length:
            nxt = source[index + 1]
            if nxt == "/":
                stop = _line_comment(source, index)
                comment = source[index:stop]
                if not comment.startswith(ALLOWED_JS_COMMENT_PREFIXES):
                    text = comment.strip()
                    violations.append(f"{rel_path}:{line + line_offset}: disallowed JS comment: {text}")
                index = stop
                continue
            if nxt == "*":
                stop, block, body = _block_comment(source, index)
                if not body.startswith(ALLOWED_JS_COMMENT_PREFIXES):
                    text = block.strip().replace("\n", " ")
                    violations.append(f"{rel_path}:{line + line_offset}: disallowed JS comment: {text}")
                line += block.count("\n")
                index = stop
                continue
            if _is_regex_position(source, index):
                index = _skip_regex(source, index)
                continue
        index += 1
    return violations


def _find_html_js_violations(source: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    for match in _SCRIPT_TAG_RE.finditer(source):
        script = match.group(1)
        start_line = source.count("\n", 0, match.start(1)) + 1
        violations += _find_js_comment_violations(script, rel_path, start_line - 1)
    return violations


def _collect_js_violations(root: Path) -> list[str]:
    violations: list[str] = []
    for rel_path in _tracked_files(root, "*.js"):
        source = (root / rel_path).read_text(encoding="utf-8")
        violations += _find_js_comment_violations(source, rel_path)
    for rel_path in _tracked_files(root, "*.html"):
        source = (root / rel_path).read_text(encoding="utf-8")
        violations += _find_html_js_violations(source, rel_path)
    return violations
