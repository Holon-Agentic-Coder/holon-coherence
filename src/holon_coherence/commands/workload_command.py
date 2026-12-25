from __future__ import annotations

import re
from collections.abc import Collection

_JOINED_LINE = "\0"
# why: a lone surrogate is never read from a command line or decoded from an escape, so it cannot be mistaken for text.
_CONTROL_LETTER = "\ud800"
_QUOTING = re.compile(r"""\$?['"]|\\""")
# why: printf %b reads '\0' and three more octal digits, while a printf format and $'...' stop after three in all.
_ESCAPES = tuple(
    re.compile(
        rf"""\\(?:(?P<control>[abfnrtv])|c.|(?P<octal>{octal})"""
        r"""|(?P<byte>x\{[0-9A-Fa-f]+|x[0-9A-Fa-f]{1,2})\}?|(?P<unicode>u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}))""",
        re.DOTALL,
    )
    for octal in ("0?[0-7]{1,3}", "[0-7]{1,3}")
)
_SHELL_PIECE = re.compile(
    r"""(?P<unreadable>\$'(?:\\[^0-7xuUc]|[^'\\])*\\[0-7xuUc])"""
    r"""|(?P<comment>(?<![^ \t\n;&|()<>`])(?:\\\n)*\#(?:\\[^\n]?|[^\n`\\])*)(?P<after_backtick>[^\n]*)"""
    r"""|(?P<quoted>\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|"(?:\\.|[^"\\])*")"""
    r"""|(?P<bracket>[$<>]?\(|\)|`)"""
    r"""|(?P<separator>[;&|\n]|(?<![^ \t\n;&|()<>`])in(?=(?:[ \t]|\\\n)+esac))"""
    r"""|(?P<unclosed>['"\\])""",
    re.DOTALL,
)
_HASH_INSIDE_WORD = re.compile(r"(?:\\\n)*\#")
_CASE_KEYWORD = re.compile(
    r"""(?:[ \t]|\\\n)*(?:(?:if|then|elif|else|while|until|do|time|coproc|!|\{)(?:[ \t]|\\\n)+)*"""
    r"""(?:(?P<case>case)(?=[ \t]|\\\n)|esac(?=[ \t\n;&|()<>`]|\\\n|\Z))"""
)


def _track_case(command: str, position: int, opened: list[str]) -> None:
    keyword = _CASE_KEYWORD.match(command, position)
    if keyword and keyword["case"]:
        opened.append("case")
    elif keyword and opened[-1:] == ["case"]:
        opened.pop()


def _closes_substitution(bracket: str, opened: list[str]) -> bool:
    if bracket == "`" and "`" in opened:
        del opened[opened.index("`") :]
        return True
    if bracket == ")":
        # why: inside an open case a ')' ends a pattern and closes nothing.
        return bool(opened) and opened[-1] not in ("`", "case") and opened.pop() != "("
    opened.append(bracket)
    return False


def text_without_comments(command: str) -> str | None:
    kept: list[str] = []
    opened: list[str] = []
    position = 0
    _track_case(command, position, opened)
    while piece := _SHELL_PIECE.search(command, position):
        if piece["unreadable"] or piece["unclosed"]:
            return None
        if piece["comment"]:
            kept.append(command[position : piece.start()])
            position = piece.end("comment" if "`" in opened else "after_backtick")
            continue
        end = piece.end()
        word_goes_on = piece["quoted"] or (piece["bracket"] and _closes_substitution(piece["bracket"], opened))
        if word_goes_on and (inside_word := _HASH_INSIDE_WORD.match(command, end)):
            end = inside_word.end()
        elif not piece["quoted"]:
            _track_case(command, end, opened)
        kept.append(command[position:end])
        position = end
    return "".join(kept) + command[position:]


def _escaped_character(escape: re.Match[str]) -> str:
    if escape["control"]:
        return _CONTROL_LETTER + escape["control"]
    code = ord(" ")
    if escape["octal"]:
        code = int(escape["octal"], 8) & 0xFF
    elif escape["byte"]:
        code = int(escape["byte"][1:].lstrip("{"), 16) & 0xFF
    elif escape["unicode"]:
        code = int(escape["unicode"][1:], 16)
    return chr(code) if code < 128 else " "


def named_program(command: str, programs: Collection[str]) -> str | None:
    letters_between = f"{_JOINED_LINE}*{_CONTROL_LETTER}?"
    spellings = "|".join(letters_between.join(program) for program in sorted(programs))
    # why: each '\n' or '\a' may be a control character, which ends a word, or the plain letter in a second shell.
    word_start = rf"(?:(?<![\w{_CONTROL_LETTER}])|(?<={_CONTROL_LETTER}\w)){_CONTROL_LETTER}?"
    named = re.compile(rf"{word_start}(?P<program>{spellings})(?!\w)", re.IGNORECASE)
    joined = command.replace("\\\n", _JOINED_LINE)
    for reading in (joined, *(escape.sub(_escaped_character, joined) for escape in _ESCAPES)):
        if match := named.search(_QUOTING.sub("", reading)):
            return match["program"].replace(_JOINED_LINE, "").replace(_CONTROL_LETTER, "").lower()
    return None
