from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.steps.sse_tap import response_content_type

EXPECTED_SUMMARY_KEYS = [
    "total_turns",
    "total_requests",
    "cache_hits",
    "cache_misses",
    "cache_hit_rate",
    "provider_cache_hit_rate",
    "tool_calls_pruned",
    "tokens_reduced",
    "chars_saved",
    "turns_summarized",
    "cache_control_injected",
    "avg_ttft_ms",
    "avg_decode_throughput_tps",
    "latest_decode_throughput_tps",
    "decode_samples",
    "avg_prefill_throughput_tps",
    "latest_prefill_tps",
    "latest_prefill_throughput_tps",
    "avg_tail_prefill_tps",
    "avg_tail_prefill_throughput_tps",
    "latest_tail_prefill_tps",
    "latest_tail_prefill_throughput_tps",
    "avg_prompt_prefill_speed_tps",
    "avg_tail_prefill_speed_tps",
    "latest_ttft_ms",
    "latest_total_time_ms",
    "total_input_tokens",
    "total_output_tokens",
    "total_cache_read_tokens",
    "total_cache_creation_tokens",
    "total_reasoning_tokens",
]


def test_to_dict_fresh_instance_key_order() -> None:
    summary = CumulativeMetrics().to_dict()
    assert list(summary.keys()) == EXPECTED_SUMMARY_KEYS
    assert summary["avg_prompt_prefill_speed_tps"] == 0
    assert summary["avg_tail_prefill_speed_tps"] == 0


def test_to_dict_aliases_follow_source_values() -> None:
    metrics = CumulativeMetrics()
    metrics.record_request()
    metrics.record_response(input_tokens=10, output_tokens=4, prefill_tps=100.0, tail_prefill_tps=40.0, ttft=0.2)
    metrics.record_response(input_tokens=6, output_tokens=2, prefill_tps=300.0, tail_prefill_tps=80.0, ttft=0.4)
    summary = metrics.to_dict()
    assert list(summary.keys()) == EXPECTED_SUMMARY_KEYS
    assert summary["latest_prefill_throughput_tps"] == summary["latest_prefill_tps"] == 300.0
    assert summary["avg_tail_prefill_throughput_tps"] == summary["avg_tail_prefill_tps"] == 60.0
    assert summary["latest_tail_prefill_throughput_tps"] == summary["latest_tail_prefill_tps"] == 80.0
    assert summary["avg_prompt_prefill_speed_tps"] == summary["avg_prefill_throughput_tps"] == 200.0
    assert summary["avg_tail_prefill_speed_tps"] == summary["avg_tail_prefill_tps"]
    assert summary["total_turns"] == 2


class _GetHeaders:
    def __init__(self, values: dict[str, str]) -> None:
        self._values = values

    def get(self, key: str) -> str | None:
        return self._values.get(key)


class _ItemsOnlyHeaders:
    def __bool__(self) -> bool:
        return True

    def items(self) -> list[tuple[str, str]]:
        return [("CONTENT-TYPE", "text/plain")]


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (object(), ""),
        (SimpleNamespace(headers=None), ""),
        (SimpleNamespace(headers={}), ""),
        (
            SimpleNamespace(headers=_GetHeaders({"Content-Type": "text/event-stream", "content-type": "x"})),
            "text/event-stream",
        ),
        (SimpleNamespace(headers=_GetHeaders({"content-type": "application/json"})), "application/json"),
        (SimpleNamespace(headers=_GetHeaders({"Content-Type": ""})), ""),
        (SimpleNamespace(headers=_GetHeaders({"Other": "v"})), ""),
        (SimpleNamespace(headers={"Content-Type": "a/b"}), "a/b"),
        (SimpleNamespace(headers={"Content-type": "mixed"}), ""),
        (SimpleNamespace(headers=_ItemsOnlyHeaders()), ""),
    ],
)
def test_response_content_type(response: Any, expected: str) -> None:
    assert response_content_type(response) == expected
