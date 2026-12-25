from __future__ import annotations

import os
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


def unverified_local_route_refusal(program: str, local_llm_base: str | None) -> str | None:
    program_name = os.path.basename(program)
    profile = _PROFILE_BY_PROGRAM.get(program_name)
    if not local_llm_base or profile is None:
        return None
    return (
        f"Error: there is no verified way to make '{program_name}' use the local model server '{local_llm_base}' "
        f"through 'holon-coherence run': it cannot pass the launch arguments that keep '{program_name}' on the "
        "local model server.\n"
        "Nothing was started and nothing was sent.\n"
        f"Use the agent command instead, e.g. holon-coherence {profile.name} --local-llm-base {local_llm_base} "
        "--model <id>\n"
        "To use the cloud deliberately, run it again without --local-llm-base, --local-llm-endpoint and "
        f'HOLON_LOCAL_LLM_BASE, e.g. holon-coherence {profile.name} -p "..."'
    )
