from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from types import MappingProxyType

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agent_profiles import AGENT_PROFILES, AgentProfile
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.container.docker_probe import is_port_in_use
from holon_coherence.container.proxy_readiness import fetch_capability
from holon_coherence.host_local import (
    PruningPlan,
    encode_declared_servers,
    expand_equivalence_class,
    parse_local_target,
)
from holon_coherence.proxy_capability import supports_local_server_names

__all__ = ["OLD_PROXY_REFUSAL", "name_local_server", "require_local_server_names"]

OLD_PROXY_REFUSAL = (
    "Error: the running proxy does not understand local server names, so nothing was started and nothing was sent; "
    "rebuild it with `holon-coherence start --build`."
)

_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in AGENT_PROFILES.values() for program in (profile.name, *profile.binaries)}
)


def require_local_server_names(port: int, fetch_fn: Callable[[int], object | None] | None = None) -> None:
    # why: with nothing listening there is no older proxy to refuse, and the first request reports the absent proxy
    if not supports_local_server_names((fetch_fn or fetch_capability)(port)) and is_port_in_use(port):
        raise CommandExit(1, OLD_PROXY_REFUSAL)


def _route_without_host_addresses(local_llm_base: str) -> LocalLlmRoute | None:
    target = parse_local_target(local_llm_base)
    if target is None:
        return None
    # why: the loopback spellings are in every declaration of this server, while a host address may have changed
    spellings = (target, *(spelling for spelling in expand_equivalence_class(target) if spelling != target))
    return LocalLlmRoute(target, spellings, encode_declared_servers((spellings,)), (), PruningPlan((), (), False))


def name_local_server(env: dict[str, str], program: str, proxy_port: int, local_llm_base: str) -> None:
    profile = _PROFILE_BY_PROGRAM.get(os.path.basename(program))
    route = _route_without_host_addresses(local_llm_base)
    if profile is not None and route is not None:
        profile.apply_local_llm_env(env, proxy_port, None, env.get("HOLON_AGENT_KEY"), route.server_path)
