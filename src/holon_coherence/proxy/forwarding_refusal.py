from __future__ import annotations

import json
from typing import Any

from holon_coherence.host_local import (
    GATEWAY_HOSTNAME,
    LocalTarget,
    is_loopback_host,
    normalize_host,
    parse_local_target,
)
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX
from holon_coherence.proxy.local_server_selection import UNMATCHED_SERVER_STATUS
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy.steps.base import Outcome, RequestContext, logger
from holon_coherence.proxy_capability import CAPABILITY_PATH

__all__ = [
    "effective_request_authority",
    "is_declared_loopback_port",
    "refuse_cloud_capability",
    "refuse_cloud_server_name_path",
    "refuse_forwarding",
    "refuse_undeclared_loopback",
]

_DEFAULT_SCHEME_PORTS = {"http": 80, "https": 443}


def _host_header_value(request: Any) -> str:
    headers = getattr(request, "headers", None)
    if not headers or not hasattr(headers, "items"):
        return ""
    for key, value in headers.items():
        if str(key).lower() == "host":
            return str(value).strip()
    return ""


def _fallback_port(request: Any) -> int | None:
    port = getattr(request, "port", None)
    if isinstance(port, int) and port > 0:
        return port
    scheme = str(getattr(request, "scheme", "") or "").lower()
    return _DEFAULT_SCHEME_PORTS.get(scheme)


def effective_request_authority(request: Any) -> LocalTarget | None:
    header = _host_header_value(request)
    if header:
        parsed = parse_local_target(header)
        if parsed is not None:
            return LocalTarget(parsed.host, parsed.port if parsed.port is not None else _fallback_port(request))
    raw_host = getattr(request, "pretty_host", "") or getattr(request, "host", "")
    host = normalize_host(str(raw_host or ""))
    if not host:
        return None
    return LocalTarget(host, _fallback_port(request))


def is_declared_loopback_port(port: int | None, servers: tuple[tuple[LocalTarget, ...], ...]) -> bool:
    return any(
        (is_loopback_host(target.host) or target.host == GATEWAY_HOSTNAME)
        and (target.port is None or target.port == port)
        for group in servers
        for target in group
    )


def refuse_forwarding(
    ctx: RequestContext,
    error_type: str,
    message: str,
    status: int = UNMATCHED_SERVER_STATUS,
) -> Outcome:
    body = json.dumps({"error": {"type": error_type, "message": message}}).encode("utf-8")
    ctx.flow.response = _make_http_response(ctx.flow, status, body, {"Content-Type": "application/json"})
    logger.warning("%s", message)
    return Outcome.HALT


def refuse_cloud_capability(ctx: RequestContext) -> Outcome:
    authority = effective_request_authority(ctx.flow.request)
    target = authority.canonical if authority is not None else "unknown host"
    return refuse_forwarding(
        ctx,
        "holon_capability_forwarding_refused",
        f"holon-coherence: refused forwarding {CAPABILITY_PATH} to non-loopback host {target}",
    )


def refuse_cloud_server_name_path(ctx: RequestContext, authority: LocalTarget | None) -> Outcome:
    target = authority.canonical if authority is not None else "unknown host"
    return refuse_forwarding(
        ctx,
        "holon_local_server_forwarding_refused",
        f"holon-coherence: refused forwarding {LOCAL_SERVER_PATH_PREFIX} path to {target}",
    )


def refuse_undeclared_loopback(
    ctx: RequestContext,
    authority: LocalTarget | None,
    servers: tuple[tuple[LocalTarget, ...], ...],
    *,
    enforce_when_empty: bool,
) -> Outcome:
    if authority is None or not is_loopback_host(authority.host):
        return Outcome.CONTINUE
    if authority.port in ctx.addon._proxy_own_ports():
        return Outcome.CONTINUE
    if not servers and not enforce_when_empty:
        return Outcome.CONTINUE
    if is_declared_loopback_port(authority.port, servers):
        return Outcome.CONTINUE
    return refuse_forwarding(
        ctx,
        "holon_undeclared_loopback_refused",
        f"holon-coherence: refused forwarding to undeclared loopback address {authority.canonical}",
    )
