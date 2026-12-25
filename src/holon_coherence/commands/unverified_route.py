from __future__ import annotations

import os
import re
import shlex
from collections.abc import Mapping
from types import MappingProxyType

from holon_coherence.commands.agent_profiles import AGENT_PROFILES, AgentProfile

UNVERIFIED_LOCAL_ROUTE_PROFILES: tuple[AgentProfile, ...] = tuple(
    profile for profile in AGENT_PROFILES.values() if not profile.verifies_local_route
)
_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in UNVERIFIED_LOCAL_ROUTE_PROFILES for program in (profile.name, *profile.binaries)}
)
UNVERIFIED_LOCAL_ROUTE_PROGRAMS: frozenset[str] = frozenset(_PROFILE_BY_PROGRAM)
_SHELL_SEPARATOR_CHARS = frozenset(";&|()")
_SHELL_PREFIX_WORDS = frozenset(("!", "{", "if", "then", "else", "elif", "do", "while", "until", "time", "exec", "env"))
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
_FALLBACK_WORD = re.compile(r"[;&|()]+|[^\s;&|()]+")


def _shell_words(command: str) -> list[str]:
    lexer = shlex.shlex(command.replace("\n", ";"), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return [word.strip("'\"") for word in _FALLBACK_WORD.findall(command)]


def shell_command_programs(command: str) -> tuple[str, ...]:
    programs: list[str] = []
    expecting_program = True
    for word in _shell_words(command):
        if word and set(word) <= _SHELL_SEPARATOR_CHARS:
            expecting_program = True
        elif expecting_program and word not in _SHELL_PREFIX_WORDS and not _ASSIGNMENT.fullmatch(word):
            programs.append(word)
            expecting_program = False
    return tuple(programs)


def unverified_workload_program(command: str) -> str | None:
    for program in shell_command_programs(command):
        if os.path.basename(program) in UNVERIFIED_LOCAL_ROUTE_PROGRAMS:
            return os.path.basename(program)
    return None


def unverified_local_route_refusal(program: str, local_llm_base: str | None, *, launcher: str = "run") -> str | None:
    program_name = os.path.basename(program)
    profile = _PROFILE_BY_PROGRAM.get(program_name)
    if not local_llm_base or profile is None:
        return None
    return (
        f"Error: there is no verified way to make '{program_name}' use the local model server '{local_llm_base}' "
        f"through 'holon-coherence {launcher}': it cannot pass the launch arguments that keep '{program_name}' on the "
        "local model server.\n"
        "Nothing was started and nothing was sent.\n"
        f"Use the agent command instead, e.g. holon-coherence {profile.name} --local-llm-base {local_llm_base} "
        "--model <id>\n"
        "To use the cloud deliberately, run it again without --local-llm-base, --local-llm-endpoint and "
        f'HOLON_LOCAL_LLM_BASE, e.g. holon-coherence {profile.name} -p "..."'
    )
