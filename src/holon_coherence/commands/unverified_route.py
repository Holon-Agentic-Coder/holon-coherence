from __future__ import annotations

import os
import re
import shlex
from collections.abc import Collection, Mapping
from types import MappingProxyType

from holon_coherence.commands.address_display import displayable_endpoint, split_user_address
from holon_coherence.commands.agent_profiles import AGENT_PROFILES, AgentProfile
from holon_coherence.commands.workload_command import QUOTING, text_without_comments

UNVERIFIED_LOCAL_ROUTE_PROFILES: tuple[AgentProfile, ...] = tuple(
    profile for profile in AGENT_PROFILES.values() if not profile.verifies_local_route
)
_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in UNVERIFIED_LOCAL_ROUTE_PROFILES for program in (profile.name, *profile.binaries)}
)
UNVERIFIED_LOCAL_ROUTE_PROGRAMS: frozenset[str] = frozenset(_PROFILE_BY_PROGRAM)
_SHELL_SEPARATOR_CHARS = frozenset(";&|()")
_SHELL_PREFIX_WORDS = frozenset(("!", "{", "if", "then", "else", "elif", "do", "while", "until", "time", "exec", "env"))
_PREFIX_VALUE_OPTIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "exec": frozenset(("-a",)),
        "env": frozenset(("-u", "--unset", "-C", "--chdir")),
        "time": frozenset(("-f", "--format", "-o", "--output")),
    }
)
_REDIRECTION = re.compile(r"[0-9]*[<>&]*[<>][<>&|]*")
_PUNCTUATION_CHARS = frozenset(";&|()<>")
_OPERATOR = re.compile(r"&>>|&>|;;&|;;|;&|&&|\|\||\|&|<<<|<<-|<<|>>|<&|>&|<>|>\||[;&|()<>]")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
_FALLBACK_WORD = re.compile(r"[;&|()]+|[^\s;&|()]+")
_JOINED_LINE = "\0"
# why: a lone surrogate is never read from a command line or decoded from an escape, so it cannot be mistaken for text.
_CONTROL_LETTER = "\ud800"
# why: printf %b reads '\0' and three more octal digits, while a printf format and $'...' stop after three in all.
_ESCAPES = tuple(
    re.compile(
        rf"""\\(?:(?P<control>[abfnrtv])|c.|(?P<octal>{octal})"""
        r"""|(?P<byte>x\{[0-9A-Fa-f]+|x[0-9A-Fa-f]{1,2})\}?|(?P<unicode>u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}))""",
        re.DOTALL,
    )
    for octal in ("0?[0-7]{1,3}", "[0-7]{1,3}")
)


def _shell_words(command: str) -> list[str]:
    text = text_without_comments(command)
    lexer = shlex.shlex((command if text is None else text).replace("\n", ";"), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return [word.strip("'\"") for word in _FALLBACK_WORD.findall(command)]
    # why: shlex glues adjacent punctuation (';>', '&&>'), hiding a separator inside a redirection token.
    return [
        part
        for word in words
        for part in (_OPERATOR.findall(word) if word and set(word) <= _PUNCTUATION_CHARS else (word,))
    ]


def _skipped_words(words: list[str], index: int, value_options: frozenset[str] | None) -> int:
    word = words[index]
    if _REDIRECTION.fullmatch(word):
        return 2
    if word.isdigit() and index + 1 < len(words) and _REDIRECTION.fullmatch(words[index + 1]):
        return 3
    if value_options is not None and word.startswith("-"):
        return 2 if word in value_options else 1
    if word in _SHELL_PREFIX_WORDS or _ASSIGNMENT.fullmatch(word):
        return 1
    return 0


def _segment_program(words: list[str]) -> str | None:
    value_options: frozenset[str] | None = None
    index = 0
    while index < len(words):
        skipped = _skipped_words(words, index, value_options)
        if not skipped:
            return words[index]
        if words[index] in _SHELL_PREFIX_WORDS:
            value_options = _PREFIX_VALUE_OPTIONS.get(words[index])
        index += skipped
    return None


def shell_command_programs(command: str) -> tuple[str, ...]:
    segments: list[list[str]] = [[]]
    for word in _shell_words(command):
        if word and set(word) <= _SHELL_SEPARATOR_CHARS:
            segments.append([])
        else:
            segments[-1].append(word)
    return tuple(program for segment in segments if (program := _segment_program(segment)) is not None)


def unverified_workload_program(command: str) -> str | None:
    for program in shell_command_programs(command):
        if os.path.basename(program) in UNVERIFIED_LOCAL_ROUTE_PROGRAMS:
            return os.path.basename(program)
    return None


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
        if match := named.search(QUOTING.sub("", reading)):
            return match["program"].replace(_JOINED_LINE, "").replace(_CONTROL_LETTER, "").lower()
    return None


def _endpoint_advice(profile: AgentProfile, local_llm_base: str) -> str:
    endpoint = displayable_endpoint(local_llm_base) if split_user_address(local_llm_base) else "<host:port>"
    return (
        "Nothing was started and nothing was sent.\n"
        f"Use the agent command instead, e.g. holon-coherence {profile.name} --local-llm-base {endpoint} "
        "--model <id>\n"
        "To use the cloud deliberately, run it again without --local-llm-base, --local-llm-endpoint and "
        f'HOLON_LOCAL_LLM_BASE, e.g. holon-coherence {profile.name} -p "..."'
    )


def unverified_local_route_refusal(program: str, local_llm_base: str | None, *, launcher: str = "run") -> str | None:
    program_name = os.path.basename(program)
    profile = _PROFILE_BY_PROGRAM.get(program_name)
    if not local_llm_base or profile is None:
        return None
    return (
        f"Error: there is no verified way to make '{program_name}' use the local model server "
        f"'{displayable_endpoint(local_llm_base)}' through 'holon-coherence {launcher}': it cannot pass the launch "
        f"arguments that keep '{program_name}' on the local model server.\n"
        f"{_endpoint_advice(profile, local_llm_base)}"
    )


def workload_refusal(command: str, local_llm_base: str | None) -> str | None:
    if not local_llm_base:
        return None
    if started := unverified_workload_program(command):
        return unverified_local_route_refusal(started, local_llm_base, launcher="ab-test")
    if named := named_program(command, UNVERIFIED_LOCAL_ROUTE_PROGRAMS):
        return (
            f"Error: the workload command names '{named}', so 'holon-coherence ab-test' cannot tell that it does "
            f"not start '{named}', which it cannot keep on the local model server.\n"
            f"If the command does not start '{named}', take the name out of the command.\n"
            f"{_endpoint_advice(_PROFILE_BY_PROGRAM[named], local_llm_base)}"
        )
    if text_without_comments(command) is None:
        return (
            "Error: 'holon-coherence ab-test' cannot read the workload command reliably, so it cannot tell which "
            "programs the command starts.\n"
            "Nothing was started and nothing was sent.\n"
            "Close every quote and write names without $'...' escapes, or run it again without "
            "HOLON_LOCAL_LLM_BASE to use the cloud."
        )
    return None
