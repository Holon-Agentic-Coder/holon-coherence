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
_COMMENT = re.compile(r"(?:\\\n)*\#(?P<until_backtick>(?:\\[^\n]?|[^\n`\\])*)[^\n]*")
_SHELL_PIECE = re.compile(
    r"""(?P<unreadable>\$'(?:\\[^0-7xuUc]|[^'\\])*\\[0-7xuUc])"""
    r"""|(?P<blank>[ \t]+)"""
    r"""|(?P<word>(?:\\\n|\$(?!['(])|[^ \t\n;&|()<>`'"\\$])+)(?P<whole>(?=[ \t\n;&|()<>`]|\Z))?"""
    r"""|(?P<quoted>\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|"(?:\\.|[^"\\])*")"""
    r"""|(?P<bracket>[$<>]?\(|\)|`)"""
    r"""|(?P<redirection>[<>][&|]?)"""
    r"""|(?P<separator>;;&?|;&|[;&|\n])""",
    re.DOTALL,
)
_BLOCK_WORDS = ("if", "then", "elif", "else", "fi", "while", "until", "do", "done", "esac", "{", "}")
_EXPECTED_AFTER = {
    **dict.fromkeys((*_BLOCK_WORDS, "!", "time", "-p", "--"), "command"),
    **dict.fromkeys(("function", "for", "select"), "name"),
    "coproc": "command or name",
    "case": "subject",
    "[[": "argument",
}


class _ShellReader:
    def __init__(self) -> None:
        self.opened = [""]
        self.expected = "command"
        self.in_word = False

    def read(self, piece: re.Match[str]) -> None:
        if piece["bracket"]:
            self._read_bracket(piece["bracket"], after_equals=piece.string.endswith("=", 0, piece.start()))
        elif piece["separator"]:
            self._read_separator(piece["separator"])
        elif piece["blank"]:
            self.in_word = False
        elif piece["word"]:
            self._read_word(piece["word"].replace("\\\n", ""), whole=piece["whole"] is not None)
        else:
            self.expected = "argument"
            self.in_word = bool(piece["quoted"])

    def _read_word(self, word: str, *, whole: bool) -> None:
        if not word or self.in_word:
            return
        self.in_word = True
        place = (self.opened[-1], self.expected, word if whole else "")
        if place == ("case", "argument", "in"):
            self.opened[-1] = self.expected = "pattern"
            return
        if place in (("pattern", "pattern", "esac"), ("branch", "command", "esac"), ("[[", "argument", "]]")):
            self.opened.pop()
            self.expected = "command"
            return
        may_be_keyword = whole and self.expected.startswith("command")
        if may_be_keyword and word in ("case", "[["):
            self.opened.append(word)
        after_plain_word = "command" if self.expected.endswith("name") else "argument"
        self.expected = _EXPECTED_AFTER.get(word, after_plain_word) if may_be_keyword else after_plain_word

    def _read_separator(self, separator: str) -> None:
        self.in_word = False
        if self.opened[-1] == "branch" and separator in (";;", ";&", ";;&"):
            self.opened[-1] = self.expected = "pattern"
        elif self.opened[-1] not in ("case", "pattern", "[[", "list"):
            self.expected = "command"

    def _read_bracket(self, bracket: str, *, after_equals: bool) -> None:
        if bracket == ")":
            self._close_bracket()
        elif bracket == "`" and "`" in self.opened:
            del self.opened[self.opened.index("`") :]
            self.expected = "argument"
            self.in_word = True
        elif bracket == "(" and self.expected == "pattern":
            self.expected = "argument"
            self.in_word = False
        else:
            is_list = bracket == "(" and (after_equals or self.opened[-1] in ("pattern", "[[", "list"))
            self.opened.append("list" if is_list else bracket)
            self.expected = "argument" if is_list else "command"
            self.in_word = False

    def _close_bracket(self) -> None:
        if self.opened[-1] == "pattern":
            self.opened[-1] = "branch"
            self.expected = "command"
            self.in_word = False
            return
        # why: a ')' cannot stand here in a real case or '[[', so the word was plain text, as in '$((case + 1))'.
        while self.opened[-1] in ("case", "branch", "[["):
            self.opened.pop()
        self.in_word = self.opened[-1] in ("$(", "<(", ">(", "list")
        self.expected = "argument" if self.in_word else "command"
        if self.opened[-1] not in ("", "`"):
            self.opened.pop()


def text_without_comments(command: str) -> str | None:
    kept: list[str] = []
    reader = _ShellReader()
    position = 0
    while position < len(command):
        if not reader.in_word and (comment := _COMMENT.match(command, position)):
            position = comment.end("until_backtick" if "`" in reader.opened else 0)
            continue
        piece = _SHELL_PIECE.match(command, position)
        if piece is None or piece["unreadable"]:
            return None
        reader.read(piece)
        kept.append(piece.group())
        position = piece.end()
    return "".join(kept)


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
