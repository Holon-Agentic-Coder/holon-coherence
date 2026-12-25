from __future__ import annotations

import re
from collections.abc import Collection

_JOINED_LINE = "\0"
_QUOTING = re.compile(r"""\$?['"]|\\""")
_CONTROL_ESCAPE = re.compile(r"\\[abfnrtv]")
_SHELL_PIECE = re.compile(
    r"""(?P<unreadable>\$'(?:\\[^0-7xuUc]|[^'\\])*\\[0-7xuUc])"""
    r"""|(?P<quoted>(?:\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|"(?:\\.|[^"\\])*")\#?)"""
    r"""|(?P<comment>(?<![^\s;&|()<>])\#[^\n]*)"""
    r"""|(?P<unclosed>['"\\])""",
    re.DOTALL,
)


def text_without_comments(command: str) -> str | None:
    if any(piece["unreadable"] or piece["unclosed"] for piece in _SHELL_PIECE.finditer(command)):
        return None
    return _SHELL_PIECE.sub(lambda piece: "" if piece["comment"] else piece[0], command)


def named_program(command: str, programs: Collection[str]) -> str | None:
    spellings = "|".join(f"{_JOINED_LINE}*".join(program) for program in sorted(programs))
    named = re.compile(rf"(?<!\w)(?:{spellings})(?!\w)", re.IGNORECASE)
    joined = command.replace("\\\n", _JOINED_LINE)
    for reading in (joined, _CONTROL_ESCAPE.sub(" ", joined)):
        if match := named.search(_QUOTING.sub("", reading)):
            return match[0].replace(_JOINED_LINE, "").lower()
    return None
