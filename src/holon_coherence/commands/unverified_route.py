from __future__ import annotations

import os
from collections.abc import Mapping
from types import MappingProxyType

from holon_coherence.commands.agent_profiles import AGENT_PROFILES, AgentProfile

LAUNCH_ARGUMENT_ROUTE_PROFILES: tuple[AgentProfile, ...] = tuple(
    profile for profile in AGENT_PROFILES.values() if profile.local_route_needs_launch_arguments
)
_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in LAUNCH_ARGUMENT_ROUTE_PROFILES for program in (profile.name, *profile.binaries)}
)
LAUNCH_ARGUMENT_ROUTE_PROGRAMS: frozenset[str] = frozenset(_PROFILE_BY_PROGRAM)


def launch_argument_route_refusal(program: str, local_llm_base: str | None) -> str | None:
    program_name = os.path.basename(program)
    profile = _PROFILE_BY_PROGRAM.get(program_name)
    if not local_llm_base or profile is None:
        return None
    return (
        f"Error: 'holon-coherence run' cannot pass the launch arguments that keep '{program_name}' on the local "
        f"model server '{local_llm_base}'.\n"
        "Nothing was started and nothing was sent.\n"
        f"Use the agent command instead, e.g. holon-coherence {profile.name} --local-llm-base {local_llm_base} "
        "--model <id>"
    )
