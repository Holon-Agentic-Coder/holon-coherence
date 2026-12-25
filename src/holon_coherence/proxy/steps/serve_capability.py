from __future__ import annotations

import json

from holon_coherence.proxy.routing import _make_http_response
from holon_coherence.proxy.steps.base import Outcome, RequestContext
from holon_coherence.proxy.steps.serve_dashboard import _is_loopback_request
from holon_coherence.proxy_capability import CAPABILITY_PATH, capability_document

__all__ = ["serve_capability"]


def serve_capability(ctx: RequestContext) -> Outcome:
    if ctx.method != "GET" or ctx.path_clean != CAPABILITY_PATH or not _is_loopback_request(ctx):
        return Outcome.CONTINUE
    body = json.dumps(capability_document()).encode("utf-8")
    ctx.flow.response = _make_http_response(ctx.flow, 200, body, {"Content-Type": "application/json"})
    return Outcome.HALT
