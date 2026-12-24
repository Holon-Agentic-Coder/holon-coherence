from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from holon_coherence.host_local import GATEWAY_HOSTNAME, targets_from_env
from holon_coherence.providers.translation_request import translate_gemini_to_openai_request
from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy.steps.base import Outcome, RequestContext
from holon_coherence.settings import CoherenceSettings, in_container

__all__ = ["LocalProtocolAdapter", "adapt_local_protocol", "register_local_protocol_adapter", "route_local_target"]

_SELF_HOSTS = ("127.0.0.1", "localhost", "127.0.0.1.nip.io", "localhost.nip.io")
_CLOUD_MODEL_HOST = re.compile(
    r"^(?:[a-z0-9-]+-)?(?:cloudcode-pa|aicode|generativelanguage|aiplatform)(?:\.[a-z0-9-]+)*\.googleapis\.com$"
)


def _is_cloud_model_host(raw_host: str) -> bool:
    return _CLOUD_MODEL_HOST.match(raw_host.lower().rstrip(".")) is not None


def _refuse_cloud_model_request(ctx: RequestContext, host: str) -> Outcome:
    message = (
        f"holon-coherence refused a cloud model request to {host}: "
        "a local model endpoint is declared, so cloud model hosts are blocked"
    )
    payload = {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": message}}
    ctx.flow.response = _make_http_response(
        ctx.flow, 403, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}
    )
    return Outcome.HALT


def route_local_target(ctx: RequestContext) -> Outcome:
    request = ctx.flow.request
    targets = targets_from_env()
    if targets:
        for host in (getattr(request, "host", "") or "", getattr(request, "pretty_host", "") or ""):
            if _is_cloud_model_host(host):
                return _refuse_cloud_model_request(ctx, host)
    req_host = (getattr(request, "pretty_host", "") or getattr(request, "host", "")).lower()
    req_port = getattr(request, "port", None)
    if req_host not in _SELF_HOSTS or req_port not in ctx.addon._proxy_own_ports():
        return Outcome.CONTINUE
    if not targets:
        return Outcome.CONTINUE
    target = targets[0]
    if in_container():
        request.host = GATEWAY_HOSTNAME
    else:
        request.host = target.host
    if target.port:
        request.port = target.port
    request.scheme = "http"
    ctx.url = getattr(request, "pretty_url", "")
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
