from __future__ import annotations

from typing import Any

from holon_coherence.host_local import LocalTarget, decode_declared_servers
from holon_coherence.local_server_cache_scope import server_scope_of
from holon_coherence.proxy.forwarding_refusal import effective_request_authority
from holon_coherence.proxy.local_server_selection import choose_local_server, read_server_name
from holon_coherence.proxy.steps.base import Outcome, RequestContext
from holon_coherence.proxy.steps.route_local_target import is_request_for_this_proxy
from holon_coherence.settings import CoherenceSettings

__all__ = ["record_server_scope"]

Servers = tuple[tuple[LocalTarget, ...], ...]


def _scope_of_target(target: LocalTarget | None, servers: Servers) -> str:
    group = next((group for group in servers if target in group), None)
    return server_scope_of(group) if group else ""


def _named_scope(request: Any, servers: Servers) -> str:
    choice = choose_local_server(read_server_name(getattr(request, "path", "") or ""), servers)
    return _scope_of_target(choice.target if choice else None, servers)


def _intercepted_scope(request: Any, servers: Servers) -> str:
    authority = effective_request_authority(request)
    if authority is None:
        return ""
    for target in (authority, LocalTarget(authority.host)):
        if scope := _scope_of_target(target, servers):
            return scope
    return ""


def record_server_scope(ctx: RequestContext) -> Outcome:
    servers = decode_declared_servers(CoherenceSettings.from_env().host_local_hosts)
    if not servers:
        scope = ""
    # why: routing strips the server name from the path, so the scope is read before routing runs
    elif is_request_for_this_proxy(ctx):
        scope = _named_scope(ctx.flow.request, servers)
    else:
        scope = _intercepted_scope(ctx.flow.request, servers)
    ctx.server_scope = scope
    ctx.flow.holon_server_scope = scope
    return Outcome.CONTINUE
