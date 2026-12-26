from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from holon_coherence.host_local import (
    LocalTarget,
    decode_declared_servers,
    is_loopback_host,
    normalize_host,
    parse_local_target,
)
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX, targets_on_this_machine
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy_capability import CAPABILITY_PATH
from holon_coherence.settings import CoherenceSettings

if TYPE_CHECKING:
    from holon_coherence.proxy.steps.base import RequestContext

logger = logging.getLogger("holon_coherence.proxy.addon")

__all__ = [
    "PROXY_SELF_HOSTS",
    "block_undeclared_loopback_connect",
    "is_loopback_port_declared",
    "refuse_cloud_internal_path",
    "refuse_undeclared_loopback",
    "request_authority",
]

PROXY_SELF_HOSTS = ("127.0.0.1", "localhost", "::1", "127.0.0.1.nip.io", "localhost.nip.io")
FORWARDING_REFUSED_STATUS = 403


def _header_value(request: Any, name: str) -> str:
    headers = getattr(request, "headers", None) or {}
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return ""


def request_authority(ctx: RequestContext) -> tuple[str, int | None]:
    request = ctx.flow.request
    host_header = _header_value(request, "host").strip()
    host = ""
    port: int | None = None
    if host_header:
        parsed = parse_local_target(host_header)
        if parsed is not None:
            host, port = parsed.host, parsed.port
        else:
            host = host_header.lower()
    else:
        raw_host = getattr(request, "pretty_host", "") or getattr(request, "host", "")
        if raw_host:
            host = normalize_host(str(raw_host))
            port = getattr(request, "port", None)
        elif ctx.url:
            parsed = parse_local_target(ctx.url)
            if parsed is not None:
                host, port = parsed.host, parsed.port
    if port is None:
        raw_port = getattr(request, "port", None)
        port = raw_port if isinstance(raw_port, int) else None
    if port is None and ctx.url:
        parsed_url = parse_local_target(ctx.url)
        if parsed_url is not None:
            port = parsed_url.port
    return host, port


def is_loopback_port_declared(port: int | None, targets: tuple[LocalTarget, ...]) -> bool:
    if port is None:
        return any(target.port is None for target in targets)
    return any(target.port is None or target.port == port for target in targets)


def block_undeclared_loopback_connect(
    data: Any, targets: tuple[LocalTarget, ...], proxy_ports: tuple[int, ...]
) -> str | None:
    server = getattr(data, "server", None)
    address = getattr(server, "address", None) if server is not None else None
    if not address:
        return None
    host, port = str(address[0]), address[1]
    if not is_loopback_host(host) or port in proxy_ports or is_loopback_port_declared(port, targets):
        return None
    if server is not None and hasattr(server, "error"):
        server.error = f"Connection to undeclared loopback port {port} blocked"
    return f"holon: BLOCKED connection to undeclared loopback port {host}:{port}"


def _refuse_forwarding(ctx: RequestContext, message: str) -> bool:
    body = json.dumps({"error": {"type": "holon_forwarding_refused", "message": message}}).encode("utf-8")
    ctx.flow.response = _make_http_response(
        ctx.flow, FORWARDING_REFUSED_STATUS, body, {"Content-Type": "application/json"}
    )
    logger.warning("%s", message)
    return True


def refuse_cloud_internal_path(ctx: RequestContext) -> bool:
    path = getattr(ctx.flow.request, "path", "") or ""
    if not (path.startswith(LOCAL_SERVER_PATH_PREFIX) or ctx.path_clean == CAPABILITY_PATH):
        return False
    host, port = request_authority(ctx)
    if host in PROXY_SELF_HOSTS and port in ctx.addon._proxy_own_ports():
        return False
    shown_path = ctx.path_clean or path
    shown_host = host or "unknown"
    return _refuse_forwarding(
        ctx,
        f"holon-coherence: refused forwarding internal path '{shown_path}' to non-proxy host '{shown_host}'",
    )


def refuse_undeclared_loopback(ctx: RequestContext) -> bool:
    host, port = request_authority(ctx)
    if not host or not is_loopback_host(host):
        return False
    if port in ctx.addon._proxy_own_ports():
        return False
    spec = CoherenceSettings.from_env().host_local_hosts
    if not decode_declared_servers(spec):
        # why: a session without any declared local server keeps its prior behaviour unchanged
        return False
    if is_loopback_port_declared(port, targets_on_this_machine(spec)):
        return False
    shown = f"{host}:{port}" if port is not None else host
    return _refuse_forwarding(
        ctx,
        f"holon-coherence: refused forwarding request to undeclared loopback port '{shown}'",
    )
