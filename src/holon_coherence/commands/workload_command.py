from __future__ import annotations

import re

QUOTING = re.compile(r"""\$?['"]|\\""")
_COMMENT = re.compile(r"(?:\\\n)*\#(?P<until_backtick>(?:\\[^\n]?|[^\n`\\])*)[^\n]*")
_OPENING = r"""(?P<opening>"|\$\{(?:!?(?:\w+|[@*\#?$!-])(?:\[[^]}"'$`]*\])?(?P<pattern>[%/\#^,]))?)"""
_SHELL_PIECE = re.compile(
    r"""(?P<unreadable>\$'(?:\\[^0-7xuUc]|[^'\\])*\\[0-7xuUc])"""
    r"""|(?P<blank>[ \t]+)"""
    r"""|(?P<word>(?:\\\n|\$\$|\$(?!['({])|[^ \t\n;&|()<>`'"\\$])+)(?P<whole>(?=[ \t\n;&|()<>`]|\Z))?"""
    r"""|(?P<quoted>\\.|\$'(?:\\.|[^'\\])*'|'[^']*')"""
    rf"""|{_OPENING}"""
    r"""|(?P<bracket>[$<>]?\(|\)|`)"""
    r"""|(?P<here>(?<!<)<<(?!<)(?P<tabs>-?)[ \t]*(?P<delimiter>(?:\\.|'[^']*'|"[^"]*"|[^\s;&|()<>'"\\`])+))"""
    r"""|(?P<redirection>[<>][&|]?)"""
    r"""|(?P<separator>;;&?|;&|[;&|\n])""",
    re.DOTALL,
)
# why: in "${x:-...}" a single quote is plain text, while in a pattern, as in "${x%...}", it quotes.
_DATA_PIECES = {
    context: re.compile(
        rf"""(?P<text>(?:\\.|\$\$|{text})+)|(?P<closing>{closing})|{_OPENING}"""
        r"""|(?P<backticks>`(?:\\.|[^`\\])*`)|(?P<bracket>\$\()""",
        re.DOTALL,
    )
    for context, closing, text in (
        ('"', '"', r"""\$(?![({])|[^"\\$`]"""),
        ('"${', "}", r"""\$(?![({])|[^"\\$`}]"""),
        ('"${%', "}", r"""\$'(?:\\.|[^'\\])*'|'[^']*'|\$(?![({'])|[^"'\\$`}]"""),
        ("${", "}", r"""\$'(?:\\[^0-7xuUc]|[^'\\])*'|'[^']*'|\$(?![({'])|[^"'\\$`}]"""),
    )
}
_WORD_BREAK_OR_QUOTE = re.compile(r"""[\s;&|()<>"'\\]""")
_EXPECTED_AFTER = {
    **dict.fromkeys(("if", "then", "elif", "else", "fi", "while", "until", "do", "done", "esac", "{", "}"), "command"),
    **dict.fromkeys(("!", "time", "-p", "--"), "command"),
    **dict.fromkeys(("function", "for", "select"), "name"),
    "coproc": "command or name",
    "case": "subject",
    "[[": "argument",
}


def _here_document(piece: re.Match[str]) -> re.Pattern[str]:
    word = piece["delimiter"].replace("\\\n", "")
    line = r"[^\n]*\n" if QUOTING.search(word) else r"(?:\\.|[^\\\n])*\n"
    indent = r"\t*" if piece["tabs"] else ""
    return re.compile(rf"(?P<body>(?:{line})*?){indent}{re.escape(QUOTING.sub('', word))}(?=\n|\Z)", re.DOTALL)


class _ShellReader:
    def __init__(self) -> None:
        self.opened = [""]
        self.expected = "command"
        self.in_word = False
        self.kept: list[list[str]] = [[]]
        self.moved: list[str] = []
        self.here_documents: list[re.Pattern[str]] = []

    def read(self, piece: re.Match[str]) -> None:
        kept = piece.group()
        # why: shlex ends a $'...' text at its first single quote, even an escaped one.
        self.kept[-1].append(re.sub(r"(\\\\)|\\'", r"\1", kept) if kept.startswith("$'") else kept)
        if piece["opening"]:
            self._open_data(piece)
        if piece["here"]:
            self.here_documents.append(_here_document(piece))
        if piece["bracket"]:
            self._read_bracket(piece["bracket"], after_equals=piece.string.endswith("=", 0, piece.start()))
            if self.opened[-1] in _DATA_PIECES:
                self.moved.append("".join(self.kept.pop()[:-1]))
        elif piece["separator"]:
            self._read_separator(piece["separator"])
        elif piece["blank"]:
            self.in_word = False
        elif piece["word"]:
            self._read_word(piece["word"].replace("\\\n", ""), whole=piece["whole"] is not None)
        else:
            self.expected = "argument"
            self.in_word = not piece["redirection"]

    def _open_data(self, piece: re.Match[str]) -> None:
        quoted_brace = '"${%' if piece["pattern"] else '"${'
        brace = quoted_brace if self.opened[-1].startswith('"') else "${"
        self.opened.append('"' if piece["opening"] == '"' else brace)

    # why: a substitution has its own quoting, so it moves out of the quoted text into a command of its own.
    def read_data(self, piece: re.Match[str]) -> None:
        in_quotes = self.opened[-1].startswith('"')
        kept = piece.group()
        if piece["bracket"]:
            self.kept.append([])
            self._read_bracket(kept, after_equals=False)
            return
        if piece["backticks"]:
            escaped = r"""\\([\\$`"])""" if in_quotes else r"\\([\\$`])"
            self.moved.append(_readable_text(re.sub(escaped, r"\1", kept[1:-1])))
            return
        if piece["opening"]:
            self._open_data(piece)
        elif piece["closing"]:
            self.opened.pop()
            in_quotes = self.opened[-1].startswith('"')
        elif self.opened[-1] != '"':
            kept = _WORD_BREAK_OR_QUOTE.sub("", kept)
        if kept != '"' or not in_quotes:
            self.kept[-1].append(kept)

    def end_of_here_documents(self, command: str, position: int) -> int:
        for here_document in self.here_documents:
            if found := here_document.match(command, position):
                # why: quotes in the body join words when a shell reads it, but are plain text to other programs.
                for reading in (text_without_comments(found["body"]), QUOTING.sub("", found["body"])):
                    self.kept[-1].append("\n" + (reading or ""))
                position = found.end()
        self.here_documents.clear()
        return position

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
        self.in_word = False
        if bracket == ")":
            self._close_bracket()
        elif bracket == "`" and "`" in self.opened:
            del self.opened[self.opened.index("`") :]
            self.expected = "argument"
            self.in_word = True
        elif bracket == "(" and self.expected == "pattern":
            self.expected = "argument"
        else:
            is_list = bracket == "(" and (after_equals or self.opened[-1] in ("pattern", "[[", "list"))
            self.opened.append("list" if is_list else bracket)
            self.expected = "argument" if is_list else "command"

    def _close_bracket(self) -> None:
        if self.opened[-1] == "pattern":
            self.opened[-1], self.expected = "branch", "command"
            return
        # why: a ')' cannot stand here in a real case or '[[', so the word was plain text, as in '$((case + 1))'.
        while self.opened[-1] in ("case", "branch", "[["):
            self.opened.pop()
        self.in_word = self.opened[-1] in ("$(", "<(", ">(", "list")
        self.expected = "argument" if self.in_word else "command"
        if self.opened[-1] not in ("", "`"):
            self.opened.pop()


def _readable_text(command: str) -> str:
    reader = _ShellReader()
    position = 0
    while position < len(command):
        data_piece = _DATA_PIECES.get(reader.opened[-1])
        if not data_piece and not reader.in_word and (comment := _COMMENT.match(command, position)):
            position = comment.end("until_backtick" if "`" in reader.opened else 0)
            continue
        piece = (data_piece or _SHELL_PIECE).match(command, position)
        if piece is None or piece.lastgroup == "unreadable":
            raise ValueError("a quote is not closed or hides text")
        position = piece.end()
        if data_piece:
            reader.read_data(piece)
        else:
            reader.read(piece)
            if piece["separator"] == "\n":
                position = reader.end_of_here_documents(command, position)
    if reader.opened[-1] in _DATA_PIECES or len(reader.kept) > 1:
        raise ValueError("a quote is not closed")
    return "\n".join(("".join(reader.kept[0]), *reader.moved))


def text_without_comments(command: str) -> str | None:
    try:
        return _readable_text(command)
    except ValueError:
        return None
