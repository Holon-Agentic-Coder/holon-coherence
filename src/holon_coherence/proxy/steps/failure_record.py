from __future__ import annotations

from typing import Any

from holon_coherence.proxy.steps.base import Outcome, ResponseContext
from holon_coherence.proxy.steps.record_metrics import _best_effort_json

__all__ = ["record_failure"]


def _load_failure_request(flow: Any) -> None:
    if getattr(flow, "req_data", None) is None and getattr(flow, "request", None) and hasattr(flow.request, "get_text"):
        req_text = flow.request.get_text()
        if req_text:
            flow.req_data = _best_effort_json(req_text)


def _load_failure_response(flow: Any) -> Any:
    resp_data = None
    if getattr(flow, "response", None) and hasattr(flow.response, "get_text"):
        resp_text = flow.response.get_text()
        if resp_text:
            resp_data = _best_effort_json(resp_text)
    return resp_data


def record_failure(ctx: ResponseContext) -> Outcome:
    flow = ctx.flow
    _load_failure_request(flow)
    resp_data = _load_failure_response(flow)
    ctx.addon._dump_flow_transaction(
        flow,
        resp_data=resp_data,
        status_code=ctx.status_code,
        is_hit=False,
        is_sse=False,
        ttft=None,
        total_time=(ctx.elapsed_ms / 1000.0),
    )
    ctx.addon.metrics.record_response(
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        reasoning_tokens=0,
        ttft=None,
        output_tps=None,
        prefill_tps=None,
        tail_prefill_tps=None,
    )
    return Outcome.CONTINUE
