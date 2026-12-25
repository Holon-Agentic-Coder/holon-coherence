from __future__ import annotations

import contextlib
import copy
import json
from typing import Any, cast

from holon_coherence.local_server_cache_scope import ScopedRequestInterceptor
from holon_coherence.payload_cleaner import in_place_cleaning
from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request
from holon_coherence.proxy.steps.base import Outcome, RequestContext, RequestInterceptor
from holon_coherence.proxy.wire_log import log_telemetry

__all__ = ["clean_payload", "passthrough_payload", "snapshot_request"]


def snapshot_request(ctx: RequestContext) -> Outcome:
    if ctx.data is None:
        return Outcome.HALT
    ctx.flow.raw_request_data = copy.deepcopy(ctx.data)
    return Outcome.CONTINUE


def passthrough_payload(ctx: RequestContext) -> Outcome:
    ctx.flow.cleaner_result = None
    ctx.flow.req_data = ctx.data
    return Outcome.HALT


def _intercept(interceptor: RequestInterceptor, url: str, data: Any, server_scope: str) -> tuple[Any, Any, Any]:
    # why: Protocol is not runtime-enforced; legacy interceptors with only intercept_request must still work
    if hasattr(interceptor, "intercept_request_with_stats"):
        # why: an interceptor without the keyword still serves cloud traffic; a scoped request must reach the scope
        if server_scope:
            scoped = cast(ScopedRequestInterceptor, interceptor)
            return scoped.intercept_request_with_stats(url, data, server_scope=server_scope)
        return interceptor.intercept_request_with_stats(url, data)
    cleaned_data, cached_resp = interceptor.intercept_request(url, data)
    return cleaned_data, cached_resp, None


def _log_cleaner(clean_res: Any) -> None:
    if (
        clean_res.chars_saved > 0
        or clean_res.tool_outputs_omitted > 0
        or clean_res.turns_summarized > 0
        or clean_res.cache_control_injected > 0
    ):
        cleaner_log = (
            f"🧹 [CLEANER_METRICS] Chars Saved: {clean_res.chars_saved} | "
            f"Tool Outputs Omitted: {clean_res.tool_outputs_omitted} | "
            f"Turns Summarized: {clean_res.turns_summarized} | "
            f"Cache Control Injected: {clean_res.cache_control_injected}"
        )
        log_telemetry(cleaner_log)


def _has_isolated_snapshot(flow: Any, data: Any) -> bool:
    raw_snapshot = getattr(flow, "raw_request_data", None)
    return raw_snapshot is not None and raw_snapshot is not data


def clean_payload(ctx: RequestContext) -> Outcome:
    flow = ctx.flow
    cleaning_scope = in_place_cleaning() if _has_isolated_snapshot(flow, ctx.data) else contextlib.nullcontext()
    with cleaning_scope:
        cleaned_data, cached_resp, clean_res = _intercept(ctx.addon.interceptor, ctx.url, ctx.data, ctx.server_scope)

    if ctx.is_local and clean_res:
        clean_res.cache_control_injected = 0
        if isinstance(cleaned_data, dict):
            cleaned_data, _ = normalize_anthropic_request(flow, cleaned_data, is_local=True)

    flow.cleaner_result = clean_res
    flow.req_data = cleaned_data
    flow.request.set_text(json.dumps(cleaned_data))

    if clean_res:
        ctx.addon.metrics.record_cleaner(clean_res)
        _log_cleaner(clean_res)

    ctx.cached_resp = cached_resp
    ctx.clean_res = clean_res
    return Outcome.CONTINUE
