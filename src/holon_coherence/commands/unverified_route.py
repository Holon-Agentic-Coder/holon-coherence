from __future__ import annotations

import os
import re
import shlex
from collections.abc import Collection, Mapping
from types import MappingProxyType

from holon_coherence.commands.address_display import UNREADABLE_ADDRESS, displayable_endpoint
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


def named_program(command: str, programs: Collection[str]) -> str | None:
    # why: the shell joins a line that ends in a backslash with the next one, so the letters may sit on two lines.
    letters = QUOTING.sub("", command.replace("\\\n", "")).lower()
    return next((program for program in sorted(programs) if program in letters), None)


def _endpoint_advice(profile: AgentProfile, local_llm_base: str) -> str:
    endpoint = displayable_endpoint(local_llm_base)
    return (
        "Nothing was started and nothing was sent.\n"
        f"Use the agent command instead, e.g. holon-coherence {profile.name} --local-llm-base "
        f"{'<host:port>' if endpoint == UNREADABLE_ADDRESS else endpoint} "
        "--model <id>\n"
        "To use the cloud deliberately, run it again without --local-llm-base, --local-llm-endpoint and "
        f'HOLON_LOCAL_LLM_BASE, e.g. holon-coherence {profile.name} -p "..."'
    )


def unverified_local_route_refusal(program: str, local_llm_base: str | None, *, launcher: str = "run") -> str | None:
    program_name = os.path.basename(program)
    profile = _PROFILE_BY_PROGRAM.get(program_name)
    if not local_llm_base or profile is None:
        return None
    endpoint = displayable_endpoint(local_llm_base)
    server = f"declared with {UNREADABLE_ADDRESS}" if endpoint == UNREADABLE_ADDRESS else f"'{endpoint}'"
    return (
        f"Error: there is no verified way to make '{program_name}' use the local model server "
        f"{server} through 'holon-coherence {launcher}': it cannot pass the launch "
        f"arguments that keep '{program_name}' on the local model server.\n"
        f"{_endpoint_advice(profile, local_llm_base)}"
    )


def workload_refusal(command: str, local_llm_base: str | None) -> str | None:
    if not local_llm_base:
        return None
    named = named_program(command, UNVERIFIED_LOCAL_ROUTE_PROGRAMS)
    if named is None and text_without_comments(command) is None:
        return (
            "Error: 'holon-coherence ab-test' cannot read the workload command reliably, so it cannot tell which "
            "programs the command starts.\n"
            "Nothing was started and nothing was sent.\n"
            "Close every quote and write names without $'...' escapes, or run it again without "
            "HOLON_LOCAL_LLM_BASE to use the cloud."
        )
    if named is None:
        return None
    if started := unverified_workload_program(command):
        return unverified_local_route_refusal(started, local_llm_base, launcher="ab-test")
    return (
        f"Error: the workload command contains the letters '{named}', so 'holon-coherence ab-test' cannot tell that "
        f"it does not start '{named}', which it cannot keep on the local model server.\n"
        f"If the command does not start '{named}', write it without these letters, for example by renaming the word "
        "or the file that contains them.\n"
        f"{_endpoint_advice(_PROFILE_BY_PROGRAM[named], local_llm_base)}"
    )
