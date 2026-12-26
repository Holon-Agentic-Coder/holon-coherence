from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

from holon_coherence.host_addresses import (
    is_local_ip,
    parse_authority,
    parse_ip_lenient,
    syntactically_reaches_this_machine,
)
from holon_coherence.host_local import LocalTarget, normalize_host
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX, targets_on_this_machine
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy_capability import CAPABILITY_PATH
from holon_coherence.settings import CoherenceSettings

if TYPE_CHECKING:
    from holon_coherence.proxy.steps.base import RequestContext

logger = logging.getLogger("holon_coherence.proxy.addon")

PROXY_SELF_HOSTS = ("127.0.0.1", "localhost", "::1", "127.0.0.1.nip.io", "localhost.nip.io")
FORWARDING_REFUSED_STATUS = 403
_ENCODED_SLASH_RE = re.compile(r"%(?:25)*2[fF]")
_MULTI_SLASH_RE = re.compile(r"/{2,}")


def normalize_internal_path(raw_path: str) -> str:
    decoded = _ENCODED_SLASH_RE.sub("/", raw_path.split("?", 1)[0])
    return _MULTI_SLASH_RE.sub("/", decoded)


def _host_header_authority(request: Any) -> tuple[str, int | None]:
    headers = getattr(request, "headers", None) or {}
    raw = next((str(v).strip() for k, v in headers.items() if str(k).lower() == "host"), "")
    return parse_authority(raw) if raw else ("", None)


def request_target_authority(ctx: RequestContext) -> tuple[str, int | None]:
    request = ctx.flow.request
    raw_host = getattr(request, "host", "")
    host = normalize_host(str(raw_host)) if raw_host else ""
    raw_port = getattr(request, "port", None)
    port: int | None = raw_port if isinstance(raw_port, int) else None
    raw_url = getattr(request, "url", "") or ctx.url
    if raw_url and (not host or port is None):
        url_host, url_port = parse_authority(str(raw_url))
        host, port = host or url_host, (url_port if port is None else port)
    return host, port


def is_proxy_self_request(ctx: RequestContext) -> bool:
    proxy_ports = ctx.addon._proxy_own_ports()
    target_host, target_port = request_target_authority(ctx)
    if target_host not in PROXY_SELF_HOSTS or target_port not in proxy_ports:
        return False
    hdr_host, hdr_port = _host_header_authority(ctx.flow.request)
    return not hdr_host or (hdr_host in PROXY_SELF_HOSTS and (hdr_port is None or hdr_port in proxy_ports))


def is_loopback_port_declared(port: int | None, targets: tuple[LocalTarget, ...]) -> bool:
    effective = 80 if port is None else port
    return any((target.port or 80) == effective for target in targets)


def _block_connect(server: Any, error_msg: str, log_msg: str) -> str:
    if server is not None and hasattr(server, "error"):
        server.error = error_msg
    return log_msg


def _check_local_port(
    server: Any, host: str, port: int, targets: tuple[LocalTarget, ...], proxy_ports: tuple[int, ...]
) -> str | None:
    if port in proxy_ports:
        msg = "Connection to proxy's own port blocked"
        return _block_connect(server, msg, f"holon: BLOCKED connection to proxy's own port {host}:{port}")
    if not is_loopback_port_declared(port, targets):
        msg = f"Connection to undeclared loopback port {port} blocked"
        return _block_connect(server, msg, f"holon: BLOCKED connection to undeclared loopback port {host}:{port}")
    return None


def _pin_server(server: Any, ip: str, port: int, sni_host: str | None = None) -> None:
    if server is None:
        return
    if sni_host and hasattr(server, "sni") and not getattr(server, "sni", None):
        server.sni = sni_host
    server.address = (ip, port)


def _resolve_and_guard(
    addon: Any,
    server: Any,
    host_port: tuple[str, int],
    policy: tuple[tuple[LocalTarget, ...], tuple[int, ...], tuple[str, ...]],
) -> str | None:
    host, port = host_port
    targets, proxy_ports, host_addresses = policy
    try:
        raw_ips = addon._resolve_host(host, port)
    except OSError:
        raw_ips = ()
    parsed_ips = [ip for raw in raw_ips if (ip := parse_ip_lenient(raw)) is not None]
    if not parsed_ips:
        msg = f"Connection to unresolvable host {host} blocked"
        return _block_connect(server, msg, f"holon: BLOCKED connection to unresolvable host {host}:{port}")
    local_ip = next((ip for ip in parsed_ips if is_local_ip(ip, host_addresses)), None)
    if local_ip is not None:
        if blocked := _check_local_port(server, host, port, targets, proxy_ports):
            return blocked
        _pin_server(server, str(local_ip), port)
        return None
    _pin_server(server, str(parsed_ips[0]), port, sni_host=host)
    return None


def guard_server_connect(
    addon: Any,
    data: Any,
    targets: tuple[LocalTarget, ...],
    proxy_ports: tuple[int, ...],
    is_in_container: bool = False,
) -> str | None:
    server = getattr(data, "server", None)
    address = getattr(server, "address", None) if server is not None else None
    if not address:
        return None
    host, port = str(address[0]), int(address[1])
    host_addresses = addon._host_addresses()
    if syntactically_reaches_this_machine(host, host_addresses, addon._host_name_fn):
        return _check_local_port(server, host, port, targets, proxy_ports)
    normalized = normalize_host(host)
    if is_in_container and any(t.host == normalized and (t.port or 80) == port for t in targets):
        return _check_local_port(server, host, port, targets, proxy_ports)
    if parse_ip_lenient(host) is not None:
        return None
    return _resolve_and_guard(addon, server, (host, port), (targets, proxy_ports, host_addresses))


def _refuse_flow(flow: Any, message: str) -> bool:
    body = json.dumps({"error": {"type": "holon_forwarding_refused", "message": message}}).encode("utf-8")
    flow.response = _make_http_response(flow, FORWARDING_REFUSED_STATUS, body, {"Content-Type": "application/json"})
    logger.warning("%s", message)
    return True


def refuse_cloud_internal_path(ctx: RequestContext) -> bool:
    raw_path = getattr(ctx.flow.request, "path", "") or ctx.path_clean
    norm = normalize_internal_path(raw_path)
    if not (norm.startswith(LOCAL_SERVER_PATH_PREFIX) or norm.rstrip("/") == CAPABILITY_PATH):
        return False
    if is_proxy_self_request(ctx):
        return False
    host, _ = request_target_authority(ctx)
    return _refuse_flow(
        ctx.flow,
        f"holon-coherence: refused forwarding internal path '{norm or raw_path}' "
        f"to non-proxy host '{host or 'unknown'}'",
    )


def refuse_undeclared_loopback(ctx: RequestContext) -> bool:
    host_addrs_fn = getattr(ctx.addon, "_host_addresses", None)
    host_addrs = host_addrs_fn() if callable(host_addrs_fn) else ()
    host_name = getattr(ctx.addon, "_host_name_fn", None)
    proxy_ports = ctx.addon._proxy_own_ports()
    targets = targets_on_this_machine(CoherenceSettings.from_env().host_local_hosts)
    target_host, target_port = request_target_authority(ctx)
    hdr_host, hdr_port = _host_header_authority(ctx.flow.request)
    if hdr_host and hdr_port is None:
        default_port = 443 if str(getattr(ctx.flow.request, "scheme", "") or "").lower() == "https" else 80
        hdr_port = target_port if hdr_host == target_host and target_port is not None else default_port
    for host, port in ((target_host, target_port), (hdr_host, hdr_port)):
        if not host or not syntactically_reaches_this_machine(host, host_addrs, host_name):
            continue
        if port in proxy_ports or is_loopback_port_declared(port, targets):
            continue
        shown = f"{host}:{port}" if port is not None else host
        return _refuse_flow(ctx.flow, f"holon-coherence: refused forwarding request to undeclared local port '{shown}'")
    return False


def refuse_undeclared_local_connect(addon: Any, flow: Any) -> bool:
    request = getattr(flow, "request", None)
    if request is None:
        return False
    host = normalize_host(str(getattr(request, "host", "") or ""))
    port = getattr(request, "port", None)
    if not host or not syntactically_reaches_this_machine(host, addon._host_addresses(), addon._host_name_fn):
        return False
    targets = targets_on_this_machine(CoherenceSettings.from_env().host_local_hosts)
    if port not in addon._proxy_own_ports() and is_loopback_port_declared(port, targets):
        return False
    shown = f"{host}:{port}" if port is not None else host
    return _refuse_flow(flow, f"holon-coherence: refused CONNECT to undeclared local port '{shown}'")
