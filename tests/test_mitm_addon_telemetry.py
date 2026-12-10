from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.metrics_math import (
    MIN_STREAMING_WINDOW_SEC,
    UNMEASURED,
    compute_decode_tps,
    compute_prefill_tps,
    compute_tail_prefill_tps,
    format_rate,
    positive_rate,
    positive_seconds,
    to_int,
)
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.timing import resolve_flow_timing
from holon_coherence.proxy.wire_log import flush_wire_logs
from tests.mitm_addon_doubles import DummyFlow, DummyRequest, DummyResponse


class TestTelemetryThroughput:
    SSE_BODY = (
        'data: {"choices":[{"delta":{"content":"he"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"llo"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":1000,"completion_tokens":100}}\n\n'
        "data: [DONE]\n\n"
    )
    JSON_BODY = json.dumps(
        {
            "choices": [{"message": {"content": "hello"}}],
            "usage": {"prompt_tokens": 1_200_000, "completion_tokens": 1500},
        }
    )
    REQUEST_BODY = json.dumps({"messages": [{"role": "user", "content": "hi"}]})

    def _addon(self, tmp_path: Any) -> MitmproxyAddon:
        return MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "logs"))

    def _flow(self, *, body: str, sse: bool) -> DummyFlow:
        response = DummyResponse(
            status_code=200,
            headers={"Content-Type": "text/event-stream"} if sse else {"Content-Type": "application/json"},
            text="" if sse else body,
        )
        flow = DummyFlow(
            request=DummyRequest(
                url="https://api.openai.com/v1/chat/completions",
                path="/v1/chat/completions",
                host="api.openai.com",
                text=self.REQUEST_BODY,
            ),
            response=response,
        )
        flow.provider = "openai"
        if sse:
            flow.sse_chunks = [body.encode("utf-8")]
        return flow

    def test_genuine_stream_yields_prefill_and_decode(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.SSE_BODY, sse=True)
        now = time.perf_counter()
        flow.request_start_time = now - 1.0
        flow.response_headers_time = now - 0.5
        flow.first_chunk_time = now - 0.5
        flow.last_chunk_time = now - 0.1
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["total_input_tokens"] == 1000
        assert snapshot["total_output_tokens"] == 100
        assert snapshot["avg_ttft_ms"] == 500.0
        assert snapshot["avg_prefill_throughput_tps"] == 2000.0
        assert snapshot["avg_decode_throughput_tps"] == 250.0
        assert snapshot["latest_decode_throughput_tps"] == 250.0
        assert snapshot["decode_samples"] == 1
        assert snapshot["latest_total_time_ms"] == 900.0

        headers = flow.response.headers
        assert headers["X-Holon-Streaming"] == "true"
        assert headers["X-Holon-TTFT-Ms"] == "500.00"
        assert headers["X-Holon-Prefill-TPS"] == "2000.0000"
        assert headers["X-Holon-Output-TPS"] == "250.0000"
        assert headers["X-Holon-Decode-Time-Sec"] == "0.400"

    def test_non_streaming_reply_never_samples_decode(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.JSON_BODY, sse=False)
        now = time.perf_counter()
        flow.request_start_time = now - 1.0
        flow.response_headers_time = now - 0.4
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["total_input_tokens"] == 1_200_000
        assert snapshot["avg_prefill_throughput_tps"] == 2_000_000.0
        assert snapshot["decode_samples"] == 0
        assert snapshot["avg_decode_throughput_tps"] == 0.0
        assert snapshot["latest_decode_throughput_tps"] == 0.0

        headers = flow.response.headers
        assert headers["X-Holon-Streaming"] == "false"
        assert headers["X-Holon-Output-TPS"] == UNMEASURED
        assert headers["X-Holon-Decode-Time-Sec"] == UNMEASURED

    def test_buffered_stream_burst_below_floor_is_unmeasured(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.SSE_BODY, sse=True)
        now = time.perf_counter()
        flow.request_start_time = now - 0.52
        flow.response_headers_time = now - 0.02
        flow.first_chunk_time = now - 0.02
        flow.last_chunk_time = now - 0.018
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["decode_samples"] == 0
        assert snapshot["avg_decode_throughput_tps"] == 0.0
        assert snapshot["avg_prefill_throughput_tps"] == 2000.0
        assert flow.response.headers["X-Holon-Output-TPS"] == UNMEASURED

    def test_missing_start_timestamp_is_unmeasured_not_zero(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.JSON_BODY, sse=False)
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["total_input_tokens"] == 1_200_000
        assert snapshot["avg_prefill_throughput_tps"] == 0.0
        assert snapshot["avg_ttft_ms"] == 0.0
        assert flow.response.headers["X-Holon-Prefill-TPS"] == UNMEASURED
        assert flow.response.headers["X-Holon-TTFT-Ms"] == UNMEASURED
        assert flow.response.headers["X-Holon-Total-Time-Ms"] == UNMEASURED

    def test_wall_clock_timestamps_recover_prefill(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.JSON_BODY, sse=False)
        flow.request.timestamp_start = 1000.0
        flow.response.timestamp_first_byte = 1000.5
        flow.response.timestamp_end = 1001.5
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["avg_ttft_ms"] == 500.0
        assert snapshot["avg_prefill_throughput_tps"] == 2_400_000.0
        assert snapshot["latest_total_time_ms"] == 1500.0
        assert snapshot["decode_samples"] == 0

    def test_wire_log_publishes_streaming_timing(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body=self.SSE_BODY, sse=True)
        now = time.perf_counter()
        flow.request_start_time = now - 1.0
        flow.response_headers_time = now - 0.5
        flow.first_chunk_time = now - 0.5
        flow.last_chunk_time = now - 0.1
        addon.response(flow)
        flush_wire_logs()

        with open(tmp_path / "logs" / "transactions.jsonl", encoding="utf-8") as handle:
            record = json.loads(handle.readlines()[-1])

        assert record["timing"] == {
            "ttft_ms": 500.0,
            "total_ms": 900.0,
            "streaming": True,
            "generation_ms": 400.0,
            "prefill_tps": 2000.0,
            "tail_prefill_tps": 2000.0,
            "decode_tps": 250.0,
        }

    def test_cumulative_metrics_ignores_unmeasured_rates(self) -> None:
        metrics = CumulativeMetrics()
        metrics.record_response(input_tokens=100, output_tokens=50, ttft=None, output_tps=None, prefill_tps=None)
        snapshot = metrics.to_dict()
        assert snapshot["avg_prefill_throughput_tps"] == 0.0
        assert snapshot["avg_decode_throughput_tps"] == 0.0
        assert snapshot["decode_samples"] == 0
        assert snapshot["latest_decode_throughput_tps"] == 0.0
        assert snapshot["latest_ttft_ms"] == 0.0

        metrics.record_response(
            input_tokens=100, output_tokens=50, ttft=0.25, output_tps=200.0, prefill_tps=400.0, total_time=0.5
        )
        snapshot = metrics.to_dict()
        assert snapshot["decode_samples"] == 1
        assert snapshot["avg_decode_throughput_tps"] == 200.0
        assert snapshot["latest_decode_throughput_tps"] == 200.0
        assert snapshot["avg_prefill_throughput_tps"] == 400.0
        assert snapshot["latest_ttft_ms"] == 250.0
        assert snapshot["latest_total_time_ms"] == 500.0

    def test_non_200_response_enters_no_rate_samples(self, tmp_path: Path) -> None:
        addon = self._addon(tmp_path)
        flow = self._flow(body='{"error":"rate_limited"}', sse=False)
        flow.response.status_code = 429
        flow.request_start_time = time.perf_counter() - 0.05
        addon.response(flow)

        snapshot = addon.metrics.to_dict()
        assert snapshot["total_turns"] == 1
        assert addon.metrics.count_ttft == 0
        assert addon.metrics.count_prefill == 0
        assert addon.metrics.count_tail_prefill == 0
        assert addon.metrics.count_decode == 0
        assert snapshot["decode_samples"] == 0
        assert snapshot["avg_decode_throughput_tps"] == 0.0
        assert snapshot["avg_prefill_throughput_tps"] == 0.0
        assert snapshot["avg_ttft_ms"] == 0.0

    def test_resolve_flow_timing_marks_buffered_reply_without_generation(self) -> None:
        now = time.perf_counter()
        flow = DummyFlow()
        flow.request_start_time = now - 1.0
        flow.response_headers_time = now - 0.2
        timing = resolve_flow_timing(flow, completed_at=now)
        assert timing.streaming is False
        assert timing.generation_sec is None
        assert timing.ttft_sec == pytest.approx(0.8, abs=0.01)
        assert timing.decode_reason() == "non-streaming"

    def test_resolve_flow_timing_reports_sub_floor_window_reason(self) -> None:
        now = time.perf_counter()
        flow = DummyFlow()
        flow.sse_chunks = [b"data: x\n\n"]
        flow.request_start_time = now - 1.0
        flow.response_headers_time = now - 0.2
        flow.first_chunk_time = now - 0.2
        flow.last_chunk_time = now - 0.199
        timing = resolve_flow_timing(flow, completed_at=now)
        assert timing.streaming is True
        assert "below floor" in timing.decode_reason()

    def test_resolve_flow_timing_epoch_fallback_requires_end_time(self) -> None:
        flow = DummyFlow()
        flow.sse_chunks = [b"data: x\n\n"]
        flow.request.timestamp_start = 0.5
        flow.response.timestamp_first_byte = 1.0
        timing = resolve_flow_timing(flow, completed_at=10.5)

        assert timing.streaming is True
        assert timing.ttft_sec == pytest.approx(0.5)
        assert timing.total_sec is None
        assert timing.generation_sec is None
        assert timing.decode_reason() == "no chunk window"

    def test_metrics_math_guards(self) -> None:
        assert compute_prefill_tps(1000, 0.5) == 2000.0
        assert compute_prefill_tps(1000, 0.0) is None
        assert compute_prefill_tps(1000, None) is None
        assert compute_prefill_tps(1000, -1.0) is None
        assert compute_prefill_tps(1000, float("nan")) is None
        assert compute_prefill_tps(0, 0.5) is None
        assert compute_prefill_tps(None, 0.5) is None

        assert compute_tail_prefill_tps(0, 0.5) is None
        assert compute_tail_prefill_tps(600, 0.3) == pytest.approx(2000.0)

        assert compute_decode_tps(100, MIN_STREAMING_WINDOW_SEC, streaming=True) == 2000.0
        assert compute_decode_tps(100, MIN_STREAMING_WINDOW_SEC - 0.001, streaming=True) is None
        assert compute_decode_tps(100, 30.0, streaming=False) is None
        assert compute_decode_tps(0, 1.0, streaming=True) is None
        assert compute_decode_tps(100, None, streaming=True) is None

        assert positive_seconds(0.1) == 0.1
        assert positive_seconds(0) is None
        assert positive_seconds(True) is None
        assert positive_seconds("nope") is None
        assert positive_seconds(float("inf")) is None
        assert positive_rate(12.5) == 12.5
        assert positive_rate(None) is None
        assert format_rate(None) == UNMEASURED
        assert format_rate(12.3456, 2) == "12.35"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (float("inf"), 0),
            (float("-inf"), 0),
            (float("nan"), 0),
            (None, 0),
            (True, 0),
            (False, 0),
            (-3, 0),
            (0, 0),
            ("12", 12),
            (7.9, 7),
            ("bad", 0),
        ],
    )
    def test_to_int_coerces_values_and_clamps(self, value: object, expected: int) -> None:
        assert to_int(value) == expected
