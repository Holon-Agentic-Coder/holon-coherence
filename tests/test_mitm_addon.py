from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.metrics_math import MITM_WIRE_LOG_DIR
from holon_coherence.payload_cleaner import CleaningResult
from holon_coherence.proxy.addon import MitmproxyAddon, MITMProxyInterceptor
from holon_coherence.proxy.dashboard import render_dashboard_html
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request
from holon_coherence.proxy.routing import is_local_target
from holon_coherence.proxy.wire_log import dump_wire_transaction
from holon_coherence.scrubbing import scrub_string
from holon_coherence.settings import CoherenceSettings
from tests.mitm_addon_doubles import DummyFlow, DummyRequest


class TestCumulativeMetrics:
    def test_initial_state(self) -> None:
        m = CumulativeMetrics()
        d = m.to_dict()
        assert d["total_turns"] == 0
        assert d["total_requests"] == 0
        assert d["cache_hits"] == 0
        assert d["cache_misses"] == 0
        assert d["cache_hit_rate"] == 0.0
        assert d["tool_calls_pruned"] == 0
        assert d["tokens_reduced"] == 0
        assert d["chars_saved"] == 0
        assert d["avg_ttft_ms"] == 0.0
        assert d["avg_decode_throughput_tps"] == 0.0

    def test_record_cleaner(self) -> None:
        m = CumulativeMetrics()
        res = CleaningResult(
            payload={},
            tool_outputs_omitted=5,
            turns_summarized=2,
            cache_control_injected=3,
            chars_saved=400,
        )
        m.record_cleaner(res)
        d = m.to_dict()
        assert d["tool_calls_pruned"] == 5
        assert d["turns_summarized"] == 2
        assert d["cache_control_injected"] == 3
        assert d["chars_saved"] == 400
        assert d["tokens_reduced"] == 100

    def test_record_requests_and_hits(self) -> None:
        m = CumulativeMetrics()
        m.record_request()
        m.record_request()
        m.record_cache_hit()
        d = m.to_dict()
        assert d["total_requests"] == 2
        assert d["cache_hits"] == 1
        assert d["cache_misses"] == 1
        assert d["cache_hit_rate"] == 0.5
        assert d["total_turns"] == 1

    def test_record_response(self) -> None:
        m = CumulativeMetrics()
        m.record_response(
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=20,
            cache_creation_tokens=10,
            reasoning_tokens=5,
            ttft=0.2,
            output_tps=25.0,
            prefill_tps=500.0,
            tail_prefill_tps=400.0,
        )
        m.record_response(
            input_tokens=200,
            output_tokens=100,
            cache_read_tokens=40,
            cache_creation_tokens=20,
            reasoning_tokens=15,
            ttft=0.4,
            output_tps=35.0,
            prefill_tps=500.0,
            tail_prefill_tps=400.0,
        )
        d = m.to_dict()
        assert d["total_turns"] == 2
        assert d["total_input_tokens"] == 300
        assert d["total_output_tokens"] == 150
        assert d["total_cache_read_tokens"] == 60
        assert d["total_cache_creation_tokens"] == 30
        assert d["total_reasoning_tokens"] == 20
        expected_avg_ttft_ms = (200.0 + 400.0) / 2
        expected_avg_decode_tps = (25.0 + 35.0) / 2
        expected_provider_cache_hit_rate = 60 / 300
        assert d["avg_ttft_ms"] == expected_avg_ttft_ms
        assert d["avg_decode_throughput_tps"] == expected_avg_decode_tps
        assert d["avg_prefill_throughput_tps"] == 500.0
        assert d["avg_tail_prefill_tps"] == 400.0
        assert d["provider_cache_hit_rate"] == expected_provider_cache_hit_rate


class TestMetricsAndDashboardEndpoints:
    def test_metrics_api_endpoint(self) -> None:
        addon = MitmproxyAddon()
        addon.metrics.record_request()
        addon.metrics.record_cleaner(CleaningResult(payload={}, tool_outputs_omitted=7, chars_saved=800))

        flow = DummyFlow(
            request=DummyRequest(
                url="http://127.0.0.1:8080/holon/api/metrics",
                method="GET",
                path="/holon/api/metrics",
            )
        )
        addon.request(flow)

        assert flow.response.status_code == 200
        assert "application/json" in flow.response.headers["Content-Type"]
        body = json.loads(flow.response.get_text())
        assert body["tool_calls_pruned"] == 7
        assert body["tokens_reduced"] == 200
        assert body["total_requests"] == 1

    def test_metrics_api_endpoint_alias(self) -> None:
        addon = MitmproxyAddon()
        flow = DummyFlow(
            request=DummyRequest(
                url="http://127.0.0.1:8080/_holon/metrics",
                method="GET",
                path="/_holon/metrics",
            )
        )
        addon.request(flow)
        assert flow.response.status_code == 200
        body = json.loads(flow.response.get_text())
        assert "total_turns" in body

    def test_dashboard_web_endpoint(self) -> None:
        addon = MitmproxyAddon()
        flow = DummyFlow(
            request=DummyRequest(
                url="http://127.0.0.1:8080/holon/",
                method="GET",
                path="/holon/",
            )
        )
        addon.request(flow)

        assert flow.response.status_code == 200
        assert "text/html" in flow.response.headers["Content-Type"]
        html = flow.response.get_text()
        assert "Holon Coherence" in html
        assert "Tool Calls Pruned" in html
        assert "Tokens Reduced" in html
        assert "Cache Hit Rate" in html
        assert "Latency & Throughput" in html
        assert "/holon/api/metrics" in html

    def test_render_dashboard_html_structure(self) -> None:
        html = render_dashboard_html()
        assert "<!DOCTYPE html>" in html
        assert "tool-calls-pruned" in html
        assert "tokens-reduced" in html
        assert "cache-hit-rate" in html
        assert "avg-ttft" in html


class TestIsLocalTarget:
    def test_loopback_and_gateway_hosts(self) -> None:
        for h in ("localhost", "127.0.0.1", "::1", "127.0.0.1.nip.io", "host.docker.internal"):
            flow = DummyFlow(request=DummyRequest(host=h, url=f"http://{h}:8080/v1/messages"))
            assert is_local_target(flow) is True

    def test_cloud_hosts_not_local(self) -> None:
        anthropic_flow = DummyFlow(
            request=DummyRequest(host="api.anthropic.com", url="https://api.anthropic.com/v1/messages")
        )
        anthropic_flow.provider = "anthropic"
        assert is_local_target(anthropic_flow) is False

        gemini_flow = DummyFlow(
            request=DummyRequest(
                host="generativelanguage.googleapis.com",
                url="https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent",
            )
        )
        gemini_flow.provider = "gemini"
        assert is_local_target(gemini_flow) is False

    def test_configured_host_local_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "192.168.1.50:8081,custom-host:11434")
        flow1 = DummyFlow(request=DummyRequest(host="192.168.1.50", port=8081))
        assert is_local_target(flow1) is True

        flow2 = DummyFlow(request=DummyRequest(host="custom-host", port=11434))
        assert is_local_target(flow2) is True

        flow_remote = DummyFlow(request=DummyRequest(host="192.168.1.99", port=8081))
        flow_remote.provider = "openai"
        assert is_local_target(flow_remote) is False


def _collect_anthropic_cache_controls_in_evaluation_order(forwarded: dict[str, Any]) -> list[dict[str, Any]]:
    cache_controls: list[dict[str, Any]] = [
        item["cache_control"]
        for section in ("tools", "system")
        for item in forwarded.get(section, [])
        if "cache_control" in item
    ]
    for msg in forwarded.get("messages", []):
        if "cache_control" in msg:
            cache_controls.append(msg["cache_control"])
        content = msg.get("content", [])
        if isinstance(content, list):
            cache_controls.extend(
                block["cache_control"] for block in content if isinstance(block, dict) and "cache_control" in block
            )
    return cache_controls


class TestAnthropicNormalizer:
    def test_normalizer_strips_vendor_constructs(self) -> None:
        data = {
            "model": "claude-3-opus",
            "thinking": {"type": "enabled", "budget_tokens": 1024},
            "output_config": {"effort": "high"},
            "context_management": {"enabled": True},
            "system": [{"type": "text", "text": "You are a coding assistant.", "cache_control": {"type": "ephemeral"}}],
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Hello", "cache_control": {"type": "ephemeral"}},
                        {"type": "text", "text": "World"},
                    ],
                }
            ],
            "tools": [
                {
                    "name": "run_command",
                    "description": "Run shell command",
                    "cache_control": {"type": "ephemeral"},
                }
            ],
        }
        headers = {
            "anthropic-beta": "thinking-2024-11-04,prompt-caching-2024-07-31",
            "Content-Type": "application/json",
        }
        flow = DummyFlow(request=DummyRequest(host="localhost", headers=headers))

        cleaned, modified = normalize_anthropic_request(flow, data, is_local=True)
        assert modified is True
        assert "thinking" not in cleaned
        assert "output_config" not in cleaned
        assert "context_management" not in cleaned
        assert "cache_control" not in cleaned["system"][0]
        assert "cache_control" not in cleaned["messages"][0]["content"][0]
        assert "cache_control" not in cleaned["tools"][0]
        assert "anthropic-beta" not in flow.request.headers
        assert flow.request.headers.get("Content-Type") == "application/json"

    def test_normalizer_skips_cloud_requests(self) -> None:
        data = {
            "model": "claude-3-opus",
            "thinking": {"type": "enabled", "budget_tokens": 1024},
        }
        flow = DummyFlow(request=DummyRequest(host="api.anthropic.com"))
        flow.provider = "anthropic"

        cleaned, modified = normalize_anthropic_request(flow, data, is_local=False)
        assert modified is False
        assert "thinking" in cleaned

    def test_addon_request_normalizes_anthropic_multi_block_system_cache_control_ttl(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "logs"))
        repeated_tool_output = "identical tool result payload " * 10
        req_payload = {
            "model": "claude-sonnet-4-20250514",
            "tools": [
                {"name": "run_command", "description": "Execute shell command"},
            ],
            "system": [
                {"type": "text", "text": "System instruction block 0", "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": "System instruction block 1"},
                {
                    "type": "text",
                    "text": "System instruction block 2",
                    "cache_control": {"type": "ephemeral", "ttl": "1h"},
                },
            ],
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": repeated_tool_output}],
                },
                {"role": "assistant", "content": [{"type": "text", "text": "First check complete."}]},
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "call_2", "content": repeated_tool_output}],
                },
                {"role": "assistant", "content": [{"type": "text", "text": "Second check complete."}]},
                {"role": "user", "content": [{"type": "text", "text": "Continue execution."}]},
            ],
        }
        flow = DummyFlow(
            request=DummyRequest(
                url="https://api.anthropic.com/v1/messages",
                host="api.anthropic.com",
                port=443,
                path="/v1/messages",
                headers={"Content-Type": "application/json"},
                text=json.dumps(req_payload),
            )
        )

        addon.request(flow)

        forwarded = json.loads(flow.request.get_text())
        cc_list = _collect_anthropic_cache_controls_in_evaluation_order(forwarded)

        assert 1 <= len(cc_list) <= 4
        ranks = [3600 if cc.get("ttl") == "1h" else 300 for cc in cc_list]
        assert ranks == sorted(ranks, reverse=True), f"TTL ranks must be non-increasing, got {ranks}"
        assert forwarded["system"][2]["cache_control"] == {"type": "ephemeral"}
        deduplicated_second_tool_output = forwarded["messages"][2]["content"][0]["content"]
        assert "[Tool output omitted:" in deduplicated_second_tool_output


def test_scrub_string_redacts_mitmweb_inspector_token() -> None:
    scrubbed = scrub_string("GET http://127.0.0.1:8081/?token=abcDEF123 HTTP/1.1")
    assert "abcDEF123" not in scrubbed
    assert "?token=[REDACTED]" in scrubbed


def test_wire_log_module_default_resolves_without_env() -> None:
    env = {key: value for key, value in os.environ.items() if key != "WIRE_LOG_DIR"}
    code = "import holon_coherence.proxy.wire_log as m; print(m.WIRE_LOG_DIR)"
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == ".holon/mitm_wire_logs" == MITM_WIRE_LOG_DIR


def test_wire_log_default_directory_is_working_directory_relative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("WIRE_LOG_DIR", raising=False)
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    monkeypatch.setattr("holon_coherence.proxy.wire_log.WIRE_LOG_DIR", MITM_WIRE_LOG_DIR)
    dump_wire_transaction({"turn_id": 1, "flow_id": "default"}).result(timeout=10)
    assert (tmp_path / ".holon" / "mitm_wire_logs" / "transactions.jsonl").is_file()


def test_wire_log_directory_env_override_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "custom"))
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    dump_wire_transaction({"turn_id": 2, "flow_id": "override"}).result(timeout=10)
    assert (tmp_path / "custom" / "transactions.jsonl").is_file()
    assert not (tmp_path / ".holon").exists()


def test_cache_dir_does_not_freeze_env_at_import_and_resolves_dynamically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = dict(os.environ)
    env["CACHE_DIR"] = str(tmp_path / "env_cache_before_import")
    code = (
        "from holon_coherence.mitm_addon import CACHE_DIR; "
        "from holon_coherence.settings import CoherenceSettings; "
        "assert CACHE_DIR == str(CoherenceSettings().cache_dir)"
    )
    subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)

    cache_a = str(tmp_path / "cache_a")
    wire_a = str(tmp_path / "wire_a")
    monkeypatch.setenv("CACHE_DIR", cache_a)
    monkeypatch.setenv("WIRE_LOG_DIR", wire_a)
    addon_a = MitmproxyAddon()
    interceptor_a = MITMProxyInterceptor()
    assert addon_a.interceptor.cache_dir == cache_a
    assert interceptor_a.cache_dir == cache_a
    assert addon_a.wire_log_dir == wire_a

    cache_b = str(tmp_path / "cache_b")
    wire_b = str(tmp_path / "wire_b")
    monkeypatch.setenv("CACHE_DIR", cache_b)
    monkeypatch.setenv("WIRE_LOG_DIR", wire_b)
    addon_b = MitmproxyAddon()
    interceptor_b = MITMProxyInterceptor()
    assert addon_b.interceptor.cache_dir == cache_b
    assert interceptor_b.cache_dir == cache_b
    assert addon_b.wire_log_dir == wire_b
    assert str(CoherenceSettings().cache_dir) != cache_b
