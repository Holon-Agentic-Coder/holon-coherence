from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from holon_coherence.host_local import GATEWAY_HOSTNAME, LocalTarget, decode_declared_servers
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX, targets_on_this_machine
from holon_coherence.providers.translation_request import translate_gemini_to_openai_request
from holon_coherence.proxy.forwarding_refusal import (
    effective_request_authority,
    refuse_cloud_server_name_path,
    refuse_undeclared_loopback,
)
from holon_coherence.proxy.local_server_selection import (
    LocalServerChoice,
    ServerName,
    choose_local_server,
    read_server_name,
)
from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy.steps.base import Outcome, RequestContext, logger
from holon_coherence.settings import CoherenceSettings, in_container

__all__ = [
    "LocalProtocolAdapter",
    "adapt_local_protocol",
    "is_request_for_this_proxy",
    "register_local_protocol_adapter",
    "route_local_target",
]

_SELF_HOSTS = ("127.0.0.1", "localhost", "::1", "127.0.0.1.nip.io", "localhost.nip.io")


def _refuse_local_request(ctx: RequestContext, choice: LocalServerChoice) -> Outcome:
    body = json.dumps({"error": {"type": "holon_local_server_refused", "message": choice.refusal}}).encode("utf-8")
    ctx.flow.response = _make_http_response(ctx.flow, choice.status, body, {"Content-Type": "application/json"})
    logger.warning("%s", choice.refusal)
    return Outcome.HALT


def _forward_to_local_server(ctx: RequestContext, name: ServerName, target: LocalTarget, on_this_machine: bool) -> None:
    request = ctx.flow.request
    if name.target is not None:
        request.path = name.remaining_path
    request.host = GATEWAY_HOSTNAME if in_container() and on_this_machine else target.host
    if target.port:
        request.port = target.port
    request.scheme = "http"
    ctx.url = getattr(request, "pretty_url", "")
    ctx.path_clean = request.path.split("?")[0].rstrip("/")


def is_request_for_this_proxy(ctx: RequestContext) -> bool:
    authority = effective_request_authority(ctx.flow.request)
    if authority is None:
        return False
    return authority.host in _SELF_HOSTS and authority.port in ctx.addon._proxy_own_ports()


def route_local_target(ctx: RequestContext) -> Outcome:
    spec = CoherenceSettings.from_env().host_local_hosts
    servers = decode_declared_servers(spec)
    path = getattr(ctx.flow.request, "path", "") or ""
    authority = effective_request_authority(ctx.flow.request)
    if not is_request_for_this_proxy(ctx):
        if path.startswith(LOCAL_SERVER_PATH_PREFIX):
            return refuse_cloud_server_name_path(ctx, authority)
        return refuse_undeclared_loopback(ctx, authority, servers, enforce_when_empty=False)
    name = read_server_name(path)
    choice = choose_local_server(name, servers)
    if choice is None:
        return Outcome.CONTINUE
    if choice.target is None:
        return _refuse_local_request(ctx, choice)
    _forward_to_local_server(ctx, name, choice.target, choice.target in targets_on_this_machine(spec))
    return Outcome.CONTINUE


def _bridge_target_model(flow: Any, url: str) -> str | None:
    settings = CoherenceSettings.from_env()
    target_model = settings.agy_model or settings.local_model
    if not target_model:
        path_or_url = getattr(flow.request, "path", "") or url
        match = re.search(r"/models/([^/:]+)", path_or_url)
        if match:
            target_model = match.group(1)
    return target_model


def _bridge_gemini(ctx: RequestContext) -> None:
    flow, url = ctx.flow, ctx.url
    flow.is_gemini_bridged = True
    target_model = _bridge_target_model(flow, url)
    data = translate_gemini_to_openai_request(ctx.data, model=target_model or "default")
    flow.request.path = "/v1/chat/completions"
    if ":streamgeneratecontent" in url.lower() or "alt=sse" in url.lower():
        data["stream"] = True
    flow.request.set_text(json.dumps(data))
    ctx.data = data


LocalProtocolAdapter = Callable[[RequestContext], None]


def _normalise_anthropic_local(ctx: RequestContext) -> None:
    ctx.data, _ = normalize_anthropic_request(ctx.flow, ctx.data, is_local=True)
    ctx.flow.request.set_text(json.dumps(ctx.data))


_LOCAL_PROTOCOL_ADAPTERS: dict[str, LocalProtocolAdapter] = {
    "gemini": _bridge_gemini,
    "anthropic": _normalise_anthropic_local,
}


def register_local_protocol_adapter(provider_name: str, adapter: LocalProtocolAdapter) -> None:
    _LOCAL_PROTOCOL_ADAPTERS[provider_name.strip().lower()] = adapter


def adapt_local_protocol(ctx: RequestContext) -> Outcome:
    if ctx.is_local and ctx.data is not None:
        adapter = _LOCAL_PROTOCOL_ADAPTERS.get(ctx.provider.strip().lower())
        if adapter is not None:
            adapter(ctx)
    return Outcome.CONTINUE
