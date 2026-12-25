from __future__ import annotations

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
from holon_coherence.container.lifecycle import ProxyStartAction
from holon_coherence.container.proxy_readiness import (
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
    "OLD_PROXY_FIX",
    "OLD_PROXY_REFUSAL",
    "STARTED_OLD_PROXY_REFUSAL",
    "format_old_proxy_fix",
    "name_local_server",
    "old_proxy_refusal_message",
    "proxy_origin_and_host",
    "require_local_server_names",
]


def format_old_proxy_fix(port: int = DEFAULT_PROXY_PORT) -> str:
    if port == DEFAULT_PROXY_PORT:
        return "stop it with `holon-coherence stop`, then run `holon-coherence start --build`."
    return f"stop it with `holon-coherence stop`, then run `holon-coherence start --port {port} --build`."


def old_proxy_refusal_message(
    port: int = DEFAULT_PROXY_PORT, *, action: ProxyStartAction = ProxyStartAction.REUSED
) -> str:
    fix = format_old_proxy_fix(port)
    if action is ProxyStartAction.STARTED:
        return (
            f"Error: the proxy this command started does not understand local server names, so nothing was sent; {fix}"
        )
    if action is ProxyStartAction.RECREATED:
        return (
            "Error: the proxy this command recreated does not understand local server names, "
            f"so nothing was sent; {fix}"
        )
    return (
        "Error: the running proxy does not understand local server names, so nothing was started and nothing was sent; "
        f"{fix}"
    )


OLD_PROXY_FIX = format_old_proxy_fix(DEFAULT_PROXY_PORT)
OLD_PROXY_REFUSAL = old_proxy_refusal_message(DEFAULT_PROXY_PORT, action=ProxyStartAction.REUSED)
STARTED_OLD_PROXY_REFUSAL = old_proxy_refusal_message(DEFAULT_PROXY_PORT, action=ProxyStartAction.STARTED)

_PROFILE_BY_PROGRAM: Mapping[str, AgentProfile] = MappingProxyType(
    {program: profile for profile in AGENT_PROFILES.values() for program in (profile.name, *profile.binaries)}
)


def proxy_origin_and_host(proxy_url: str, fallback_port: int) -> tuple[str, str, int]:
    try:
        parts = urlsplit(proxy_url if "://" in proxy_url else f"http://{proxy_url}")
        port = parts.port or fallback_port
    except ValueError:
        return f"http://127.0.0.1:{fallback_port}", "127.0.0.1", fallback_port
    scheme = parts.scheme or "http"
    host = parts.hostname or "127.0.0.1"
    host_part = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host_part}:{port}", host, port


def _read_remote_capability(host: str, port: int) -> bytes:
    host_part = f"[{host}]" if ":" in host else host
    req = urllib.request.Request(
        f"http://{host_part}:{port}{CAPABILITY_PATH}", headers={"User-Agent": "holon-coherence-capability"}
    )
    with _urlopen_no_proxy(req, timeout=CAPABILITY_PROBE_TIMEOUT_SECONDS) as resp:
        return bytes(resp.read())


def _is_remote_port_listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def require_local_server_names(
    port: int,
    fetch_fn: Callable[[int], object | None] | None = None,
    *,
    started: bool = False,
    action: ProxyStartAction | None = None,
    proxy_host: str = "127.0.0.1",
) -> None:
    effective_action = (
        action if action is not None else (ProxyStartAction.STARTED if started else ProxyStartAction.REUSED)
    )
    if fetch_fn is not None or proxy_host == "127.0.0.1":
        capability = (fetch_fn or fetch_capability)(port)
        listening = is_port_in_use(port)
    else:
        capability = fetch_capability(
            port, read_fn=lambda target_port: _read_remote_capability(proxy_host, target_port)
        )
        listening = _is_remote_port_listening(proxy_host, port)
    # why: with nothing listening there is no older proxy to refuse, and the first request reports the absent proxy
    if not supports_local_server_names(capability) and listening:
        raise CommandExit(1, old_proxy_refusal_message(port, action=effective_action))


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
    proxy_origin: str = "",
) -> None:
    profile = _PROFILE_BY_PROGRAM.get(os.path.basename(program))
    route = _route_without_host_addresses(local_llm_base)
    # why: without a name the session's traffic stays on its own route, so the caller's base address and key stay too
    if profile is not None and route is not None and route.server_path:
        profile.apply_local_llm_env(
            env, proxy_origin or proxy_port, None, env.get("HOLON_AGENT_KEY"), route.server_path
        )
