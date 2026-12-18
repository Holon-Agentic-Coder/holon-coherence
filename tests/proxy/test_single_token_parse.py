from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.parsers.tokens import extract_detailed_token_counts, extract_token_counts
from holon_coherence.proxy.steps import record_metrics as record_metrics_module
from holon_coherence.proxy.steps import wire_record as wire_record_module
from holon_coherence.proxy.steps.base import Outcome, ResponseContext
from holon_coherence.proxy.steps.record_metrics import compute_telemetry, dump_miss_transaction
from holon_coherence.proxy.steps.wire_record import WireTransaction, build_wire_record

OPENAI_REQUEST = {
    "model": "gpt-4o",
    "messages": [{"role": "user", "content": "hello world"}],
}

OPENAI_JSON_RESPONSE: dict[str, Any] = {
    "id": "chatcmpl-abc123",
    "object": "chat.completion",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hi there"},
            "finish_reason": "stop",
        }
    ],
    "usage": {
        "prompt_tokens": 12,
        "completion_tokens": 34,
        "prompt_tokens_details": {"cached_tokens": 5},
        "completion_tokens_details": {"reasoning_tokens": 2},
    },
}

OPENAI_SSE_RESPONSE = (
    'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"hi"}}]}\n\n'
    'data: {"choices":[{"index":0,"delta":{"content":" there"},"finish_reason":"stop"}]}\n\n'
    'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":7,'
    '"prompt_tokens_details":{"cached_tokens":5},"completion_tokens_details":{"reasoning_tokens":1}}}\n\n'
    "data: [DONE]\n\n"
)


class _Req:
    def __init__(self, url: str, text: str = ""):
        self.pretty_url = url
        self.headers: dict[str, str] = {}
        self._text = text

    def get_text(self) -> str:
        return self._text


class _Addon:
    default_passive = False
    total_requests = 1
    cache_hits = 0
    _base_wire_log_dir: str | None = None
    wire_log_dir = "/tmp/holon-wire-test"
    metrics: Any = None
    interceptor: Any = None

    def _proxy_own_ports(self) -> tuple[int, ...]:
        return ()

    def __init__(self) -> None:
        self.captured: list[dict[str, Any]] = []

    def _dump_flow_transaction(self, flow: Any, resp_data: Any, status_code: int = 200, **fields: Any) -> None:
        # why: mirror the real addon forwarding so WireTransaction(**fields) is what the steps actually feed it
        self.captured.append({"resp_data": resp_data, "status_code": status_code, "fields": fields})


def _flow(req_data: Any) -> SimpleNamespace:
    flow = SimpleNamespace(
        id="f-1",
        request=_Req("https://api.openai.com/v1/chat/completions"),
        response=None,
        provider="openai",
        req_data=req_data,
    )
    return flow


def _ctx(flow: SimpleNamespace, resp_data: Any, is_sse: bool) -> tuple[ResponseContext, _Addon]:
    addon = _Addon()
    ctx = ResponseContext(
        addon=addon,
        flow=flow,
        url=flow.request.pretty_url,
        status_code=200,
        provider="openai",
        req_data=flow.req_data,
        resp_data=resp_data,
        is_sse=is_sse,
    )
    return ctx, addon


@pytest.fixture
def counters(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"token_counts": 0, "detailed_token_counts": 0}

    real_counts = extract_token_counts
    real_detailed = extract_detailed_token_counts

    def counting_counts(*args: Any, **kwargs: Any) -> Any:
        calls["token_counts"] += 1
        return real_counts(*args, **kwargs)

    def counting_detailed(*args: Any, **kwargs: Any) -> Any:
        calls["detailed_token_counts"] += 1
        return real_detailed(*args, **kwargs)

    monkeypatch.setattr(record_metrics_module, "extract_token_counts", counting_counts)
    monkeypatch.setattr(wire_record_module, "extract_detailed_token_counts", counting_detailed)
    return calls


@pytest.mark.parametrize(
    ("resp_data", "is_sse"),
    [(OPENAI_JSON_RESPONSE, False), (OPENAI_SSE_RESPONSE, True)],
)
def test_miss_pipeline_parses_tokens_exactly_once(
    monkeypatch: pytest.MonkeyPatch, counters: dict[str, int], resp_data: Any, is_sse: bool
) -> None:
    flow = _flow(dict(OPENAI_REQUEST))
    ctx, addon = _ctx(flow, resp_data, is_sse)
    expected_usage = extract_detailed_token_counts(ctx.req_data, ctx.resp_data, "openai")

    assert compute_telemetry(ctx) is Outcome.CONTINUE
    assert dump_miss_transaction(ctx) is Outcome.CONTINUE

    captured = addon.captured[0]["fields"]
    tx = WireTransaction(**captured)
    record = build_wire_record(addon, flow, ctx.resp_data, 200, tx)

    assert counters["token_counts"] == 1
    assert counters["detailed_token_counts"] == 0
    assert record["response"]["usage"] == expected_usage


def test_build_wire_record_without_shared_counts_still_parses_once(
    monkeypatch: pytest.MonkeyPatch, counters: dict[str, int]
) -> None:
    flow = _flow(dict(OPENAI_REQUEST))
    addon = _Addon()

    record = build_wire_record(addon, flow, OPENAI_JSON_RESPONSE, 200, WireTransaction(is_hit=True))

    assert counters["token_counts"] == 0
    assert counters["detailed_token_counts"] == 1
    usage = record["response"]["usage"]
    assert usage["cache_read_input_tokens"] == usage["input_tokens"]
    assert list(usage) == [
        "input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ]
