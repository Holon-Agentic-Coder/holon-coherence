from __future__ import annotations

from typing import Any

from holon_coherence.host_local import LocalTarget, decode_declared_servers, normalize_host
from holon_coherence.local_server_cache_scope import server_scope_of
from holon_coherence.proxy.local_server_selection import choose_local_server, read_server_name
from holon_coherence.proxy.steps.base import Outcome, RequestContext
from holon_coherence.proxy.steps.route_local_target import _SELF_HOSTS
from holon_coherence.settings import CoherenceSettings

__all__ = ["record_server_scope"]

Servers = tuple[tuple[LocalTarget, ...], ...]


# why: routing strips the server name from the path, so its self-host test is repeated before routing runs
def _is_request_for_this_proxy(ctx: RequestContext) -> bool:
    request = ctx.flow.request
    req_host = (getattr(request, "pretty_host", "") or getattr(request, "host", "")).lower()
    return req_host in _SELF_HOSTS and getattr(request, "port", None) in ctx.addon._proxy_own_ports()


def _scope_of_target(target: LocalTarget | None, servers: Servers) -> str:
    group = next((group for group in servers if target in group), None)
    return server_scope_of(group) if group else ""


def _named_scope(request: Any, servers: Servers) -> str:
    choice = choose_local_server(read_server_name(getattr(request, "path", "") or ""), servers)
    return _scope_of_target(choice.target if choice else None, servers)


def _intercepted_scope(request: Any, servers: Servers) -> str:
    host = normalize_host(str(getattr(request, "host", "") or ""))
    port = getattr(request, "port", None)
    for target in (LocalTarget(host, port), LocalTarget(host)):
        if scope := _scope_of_target(target, servers):
            return scope
    return ""


def record_server_scope(ctx: RequestContext) -> Outcome:
    servers = decode_declared_servers(CoherenceSettings.from_env().host_local_hosts)
    if not servers:
        scope = ""
    elif _is_request_for_this_proxy(ctx):
        scope = _named_scope(ctx.flow.request, servers)
    else:
        scope = _intercepted_scope(ctx.flow.request, servers)
    ctx.server_scope = scope
    ctx.flow.holon_server_scope = scope
    return Outcome.CONTINUE
