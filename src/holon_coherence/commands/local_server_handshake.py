from __future__ import annotations

import json
import os
import socket
import urllib.request
from collections.abc import Callable, Mapping
from types import MappingProxyType
from urllib.parse import urlsplit

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agent_profiles import AGENT_PROFILES, AgentProfile
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.container.docker_probe import is_port_in_use
from holon_coherence.container.proxy_readiness import (
    _READINESS_NETWORK_ERRORS,
    CAPABILITY_PROBE_TIMEOUT_SECONDS,
    _urlopen_no_proxy,
    fetch_capability,
)
from holon_coherence.host_local import (
    PruningPlan,
    encode_declared_servers,
    expand_equivalence_class,
    parse_local_target,
)
from holon_coherence.proxy_capability import CAPABILITY_PATH, supports_local_server_names
from holon_coherence.settings import DEFAULT_PROXY_PORT

__all__ = [
    "OLD_PROXY_REFUSAL",
    "RECREATED_OLD_PROXY_REFUSAL",
    "STARTED_OLD_PROXY_REFUSAL",
    "format_url_host",
    "name_local_server",
    "old_proxy_fix",
    "old_proxy_refusal",
    "parse_proxy_host_port",
    "require_local_server_names",
]


def old_proxy_fix(port: int = DEFAULT_PROXY_PORT) -> str:
    port_flag = "" if port == DEFAULT_PROXY_PORT else f" --port {port}"
    return f"stop it with `holon-coherence stop`, then run `holon-coherence start{port_flag} --build`."


def old_proxy_refusal(port: int = DEFAULT_PROXY_PORT, *, action: str = "reused") -> str:
    fix = old_proxy_fix(port)
    if action == "started":
        return (
            f"Error: the proxy this command started does not understand local server names, so nothing was sent; {fix}"
        )
    if action == "recreated":
        return (
            "Error: this command recreated the running proxy container, which still does not understand "
            f"local server names, so nothing was sent; {fix}"
        )
    return (
        "Error: the running proxy does not understand local server names, so nothing was started and nothing was sent; "
        f"{fix}"
    )


OLD_PROXY_FIX = old_proxy_fix(DEFAULT_PROXY_PORT)
OLD_PROXY_REFUSAL = old_proxy_refusal(DEFAULT_PROXY_PORT, action="reused")
STARTED_OLD_PROXY_REFUSAL = old_proxy_refusal(DEFAULT_PROXY_PORT, action="started")
RECREATED_OLD_PROXY_REFUSAL = old_proxy_refusal(DEFAULT_PROXY_PORT, action="recreated")

_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in AGENT_PROFILES.values() for program in (profile.name, *profile.binaries)}
)


def format_url_host(host: str) -> str:
    stripped = host.strip().strip("[]")
    return f"[{stripped}]" if ":" in stripped else stripped


def parse_proxy_host_port(proxy_url: str, default_port: int) -> tuple[str, int]:
    try:
        parts = urlsplit(proxy_url if "://" in proxy_url else f"http://{proxy_url}")
        port = parts.port or default_port
    except ValueError:
        return "127.0.0.1", default_port
    return parts.hostname or "127.0.0.1", port


def _fetch_remote_capability(proxy_host: str, port: int) -> object | None:
    req = urllib.request.Request(
        f"http://{format_url_host(proxy_host)}:{port}{CAPABILITY_PATH}",
        headers={"User-Agent": "holon-coherence-capability"},
    )
    try:
        with _urlopen_no_proxy(req, timeout=CAPABILITY_PROBE_TIMEOUT_SECONDS) as resp:
            return json.loads(bytes(resp.read()).decode("utf-8"))
    except (*_READINESS_NETWORK_ERRORS, json.JSONDecodeError, UnicodeDecodeError):
        return None


def _proxy_is_listening(port: int, proxy_host: str) -> bool:
    if proxy_host == "127.0.0.1":
        return is_port_in_use(port)
    try:
        with socket.create_connection((proxy_host, port), timeout=0.5):
            return True
    except OSError:
        return False


def require_local_server_names(
    port: int,
    fetch_fn: Callable[[int], object | None] | None = None,
    *,
    started: bool = False,
    action: str | None = None,
    proxy_host: str = "127.0.0.1",
) -> None:
    resolved_action = action or ("started" if started else "reused")
    if fetch_fn is not None:
        capability = fetch_fn(port)
    elif proxy_host == "127.0.0.1":
        capability = fetch_capability(port)
    else:
        capability = _fetch_remote_capability(proxy_host, port)
    # why: with nothing listening there is no older proxy to refuse, and the first request reports the absent proxy
    if not supports_local_server_names(capability) and _proxy_is_listening(port, proxy_host):
        raise CommandExit(1, old_proxy_refusal(port, action=resolved_action))


def _route_without_host_addresses(local_llm_base: str) -> LocalLlmRoute | None:
    target = parse_local_target(local_llm_base)
    if target is None:
        return None
    # why: the loopback spellings are in every declaration of this server, while a host address may have changed
    spellings = (target, *(spelling for spelling in expand_equivalence_class(target) if spelling != target))
    return LocalLlmRoute(target, spellings, encode_declared_servers((spellings,)), (), PruningPlan((), (), False))


def name_local_server(
    env: dict[str, str],
    program: str,
    proxy_port: int,
    local_llm_base: str,
    *,
    proxy_host: str = "127.0.0.1",
) -> None:
    profile = _PROFILE_BY_PROGRAM.get(os.path.basename(program))
    route = _route_without_host_addresses(local_llm_base)
    # why: without a name the session's traffic stays on its own route, so the caller's base address and key stay too
    if profile is not None and route is not None and route.server_path:
        profile.apply_local_llm_env(env, (proxy_host, proxy_port), None, env.get("HOLON_AGENT_KEY"), route.server_path)
