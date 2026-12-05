from __future__ import annotations

import json
import time

from holon_coherence.proxy.steps._compat import _get_is_local_target
from holon_coherence.proxy.steps.base import Outcome, RequestContext, logger

__all__ = ["identify_provider", "parse_request_body"]


def parse_request_body(ctx: RequestContext) -> Outcome:
    try:
        content = ctx.flow.request.get_text()
        if content:
            ctx.data = json.loads(content)
    except (ValueError, RecursionError) as exc:  # why: a non-JSON or undecodable request body must still be proxied
        logger.debug("Non-JSON or unparseable request body for endpoint %s: %s", ctx.url, exc)
    return Outcome.CONTINUE


def identify_provider(ctx: RequestContext) -> Outcome:
    provider = ctx.addon.interceptor.detect_provider(ctx.url, ctx.data)
    if provider == "unknown":
        return Outcome.HALT
    flow, addon = ctx.flow, ctx.addon
    ctx.provider = provider
    flow.provider = provider
    flow.request_start_time = time.perf_counter()
    addon.total_requests += 1
    addon.metrics.record_request()
    ctx.is_local = _get_is_local_target()(flow)
    return Outcome.CONTINUE
