from __future__ import annotations

import re
from collections.abc import Collection

_JOINED_LINE = "\0"
_QUOTING = re.compile(r"""\$?['"]|\\""")
_ESCAPE = re.compile(
    r"""\\(?:[abfnrtv]|c.|0?(?P<octal>[0-7]{1,3})"""
    r"""|(?P<hexadecimal>x\{[0-9A-Fa-f]+|x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8})\}?)""",
    re.DOTALL,
)
_SHELL_PIECE = re.compile(
    r"""(?P<unreadable>\$'(?:\\[^0-7xuUc]|[^'\\])*\\[0-7xuUc])"""
    r"""|(?P<comment>(?<![^ \t\n;&|()<>`])(?:\\\n)*\#(?:\\[^\n]?|[^\n`\\])*)(?P<after_backtick>[^\n]*)"""
    r"""|(?P<quoted>\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|"(?:\\.|[^"\\])*")"""
    r"""|(?P<bracket>[$<>]?\(|\)|`)"""
    r"""|(?P<unclosed>['"\\])""",
    re.DOTALL,
)
_HASH_INSIDE_WORD = re.compile(r"(?:\\\n)*\#")


def _closes_substitution(bracket: str, opened: list[str]) -> bool:
    if bracket == "`" and "`" in opened:
        del opened[opened.index("`") :]
        return True
    if bracket == ")":
        return bool(opened) and opened[-1] != "`" and opened.pop() != "("
    opened.append(bracket)
    return False


def text_without_comments(command: str) -> str | None:
    kept: list[str] = []
    opened: list[str] = []
    position = 0
    while piece := _SHELL_PIECE.search(command, position):
        if piece["unreadable"] or piece["unclosed"]:
            return None
        if piece["comment"]:
            kept.append(command[position : piece.start()])
            position = piece.end("comment" if "`" in opened else "after_backtick")
            continue
        end = piece.end()
        word_goes_on = piece["quoted"] or _closes_substitution(piece["bracket"], opened)
        if word_goes_on and (inside_word := _HASH_INSIDE_WORD.match(command, end)):
            end = inside_word.end()
        kept.append(command[position:end])
        position = end
    return "".join(kept) + command[position:]


def _escaped_character(escape: re.Match[str]) -> str:
    code = ord(" ")
    if escape["octal"]:
        code = int(escape["octal"], 8)
    elif escape["hexadecimal"]:
        code = int(escape["hexadecimal"][1:].lstrip("{"), 16)
    return chr(code) if code < 128 else " "


def named_program(command: str, programs: Collection[str]) -> str | None:
    spellings = "|".join(f"{_JOINED_LINE}*".join(program) for program in sorted(programs))
    named = re.compile(rf"(?<!\w)(?:{spellings})(?!\w)", re.IGNORECASE)
    joined = command.replace("\\\n", _JOINED_LINE)
    for reading in (joined, _ESCAPE.sub(" ", joined), _ESCAPE.sub(_escaped_character, joined)):
        if match := named.search(_QUOTING.sub("", reading)):
            return match[0].replace(_JOINED_LINE, "").lower()
    return None
