from __future__ import annotations

import json

from holon_coherence.proxy.forwarding_refusal import normalize_internal_path, refuse_cloud_internal_path
from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy.steps.base import Outcome, RequestContext
from holon_coherence.proxy.steps.serve_dashboard import is_loopback_request
from holon_coherence.proxy_capability import CAPABILITY_PATH, capability_document

__all__ = ["serve_capability"]


def serve_capability(ctx: RequestContext) -> Outcome:
    raw_path = getattr(ctx.flow.request, "path", "") or ctx.path_clean
    if normalize_internal_path(raw_path).rstrip("/") != CAPABILITY_PATH:
        return Outcome.CONTINUE
    if refuse_cloud_internal_path(ctx):
        return Outcome.HALT
    if ctx.method != "GET" or not is_loopback_request(ctx):
        return Outcome.CONTINUE
    body = json.dumps(capability_document()).encode("utf-8")
    ctx.flow.response = _make_http_response(ctx.flow, 200, body, {"Content-Type": "application/json"})
    return Outcome.HALT
