from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from holon_coherence.parsers.sse import extract_sse_content, extract_sse_token_counts, find_nested_key
from holon_coherence.parsers.tokens import extract_token_counts
from holon_coherence.providers._common import estimate_chars
from holon_coherence.proxy.addon import MitmproxyAddon, MITMProxyInterceptor
from holon_coherence.proxy.timing import derive_turn_id, get_header_case_insensitive
from holon_coherence.proxy.wire_log import (
    _get_wire_log_executor,
    _write_transaction_sync,
    dump_wire_transaction,
    flush_wire_logs,
    is_passive_monitoring,
    is_wire_logging_enabled,
    log_telemetry,
    shutdown_wire_logs,
)
from holon_coherence.scrubbing import REDACTED_VALUE, scrub_payload
from tests.test_mitm_addon_lifecycle import MockFlow, MockRequest, MockResponse


def _sse(*payloads: dict[str, Any] | str, prefix: str = "data: ") -> str:
    rendered = []
    for payload in payloads:
        body = payload if isinstance(payload, str) else json.dumps(payload)
        rendered.append(f"{prefix}{body}")
    return "\n".join(rendered)


class TestScrubPayload:
    def test_nested_structures_and_secret_keys(self) -> None:
        payload = {
            "api_key": "sk-real12345678901234567890",
            "password": "mypassword",
            "nested": {
                "token": "tok123",
                "normal": "hello",
                "items": [
                    {"client_secret": "secretvalue", "data": "clean"},
                    ("refresh_token", "refreshtok"),
                ],
            },
        }
        scrubbed = scrub_payload(payload)
        assert scrubbed["api_key"] == "[REDACTED]"
        assert scrubbed["password"] == "[REDACTED]"
        assert scrubbed["nested"]["token"] == "[REDACTED]"
        assert scrubbed["nested"]["normal"] == "hello"
        assert scrubbed["nested"]["items"][0]["client_secret"] == "[REDACTED]"
        assert scrubbed["nested"]["items"][0]["data"] == "clean"

    def test_secret_string_values_in_payload(self) -> None:
        jwt_part = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.doNotLeakThisSignature"
        payload = {
            "prompt": f"Here is key sk-ant-api03-abcdef12345678901234567890 and Bearer {jwt_part}",
        }
        scrubbed = scrub_payload(payload)
        assert "sk-ant-" not in scrubbed["prompt"]
        assert "[REDACTED_SECRET]" in scrubbed["prompt"]

    def test_max_depth_guard(self) -> None:
        deep = {"a": {"b": {"c": 1}}}
        assert scrub_payload(deep, max_depth=0) == REDACTED_VALUE

    def test_primitive_and_empty_types(self) -> None:
        assert scrub_payload(123) == 123
        assert scrub_payload(None) is None
        assert scrub_payload(True) is True


class TestWireLoggingAndUtilities:
    @pytest.mark.parametrize(
        ("val", "expected"),
        [("0", False), ("false", False), ("no", False), ("off", False), ("1", True), ("true", True), ("yes", True)],
    )
    def test_is_wire_logging_enabled(self, monkeypatch: pytest.MonkeyPatch, val: str, expected: bool) -> None:
        monkeypatch.setenv("ENABLE_WIRE_LOGGING", val)
        assert is_wire_logging_enabled() == expected

    @pytest.mark.parametrize(
        ("val", "expected"),
        [("1", True), ("true", True), ("yes", True), ("on", True), ("0", False), ("false", False)],
    )
    def test_is_passive_monitoring(self, monkeypatch: pytest.MonkeyPatch, val: str, expected: bool) -> None:
        monkeypatch.setenv("HOLON_PASSIVE_MONITORING", val)
        assert is_passive_monitoring() == expected

    def test_get_wire_log_executor_and_shutdown(self) -> None:
        shutdown_wire_logs()
        exec1 = _get_wire_log_executor()
        assert exec1 is not None
        exec2 = _get_wire_log_executor()
        assert exec1 is exec2
        shutdown_wire_logs()

    def test_write_transaction_sync_and_atomic_replace(self, tmp_path: Path) -> None:
        log_dir = str(tmp_path / "sync_logs")
        record = {"turn_id": "test_turn", "flow_id": "flow1", "status": 200}
        _write_transaction_sync(record, log_dir)
        assert (tmp_path / "sync_logs" / "turn_test_turn_flow1.json").exists()
        assert (tmp_path / "sync_logs" / "transactions.jsonl").exists()

    def test_dump_wire_transaction_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ENABLE_WIRE_LOGGING", "0")
        fut = dump_wire_transaction({"test": 1})
        assert fut.done()
        assert fut.result() is None

    def test_get_header_case_insensitive(self) -> None:
        assert get_header_case_insensitive(None, "X-Test") is None
        assert get_header_case_insensitive({"x-test": "found"}, "X-Test") == "found"
        assert get_header_case_insensitive({"Other": "val"}, "X-Test") is None

        class FakeHeaders:
            def items(self) -> list[tuple[str, str]]:
                return [("X-Special", "special_value")]

        assert get_header_case_insensitive(FakeHeaders(), "x-special") == "special_value"

    def test_derive_turn_id_precedence(self) -> None:
        assert derive_turn_id({"x-holon-turn-id": "5"}, None) == 5
        assert derive_turn_id({"x-holon-turn-id": "five"}, None) == "five"

        payload_messages = {
            "messages": [
                {"role": "user", "content": "1"},
                {"role": "assistant", "content": "2"},
                {"role": "user", "content": "3"},
                {"role": "assistant", "content": "4"},
            ]
        }
        assert derive_turn_id({}, payload_messages) == 3

        payload_contents = {
            "contents": [
                {"role": "user", "parts": []},
                {"role": "model", "parts": []},
            ]
        }
        assert derive_turn_id({}, payload_contents) == 2

        assert derive_turn_id({}, {}, fallback_id=99) == 99

    def test_find_nested_key_edge_cases(self) -> None:
        assert find_nested_key("string", "key") is None
        assert find_nested_key({}, "key") is None
        assert find_nested_key({"a": 1}, "key", max_depth=0) is None
        assert find_nested_key({"a": {"b": {"target": "hit"}}}, "target") == "hit"
        assert find_nested_key([{"target": "list_hit"}], "target") == "list_hit"
        assert find_nested_key({"a": [{"b": 1}]}, "b") == 1

    def test_log_telemetry(self, monkeypatch: pytest.MonkeyPatch) -> None:
        log_telemetry("testing info log")

        class FakeLog:
            def __init__(self) -> None:
                self.messages: list[str] = []

            def info(self, msg: str) -> None:
                self.messages.append(msg)

        class FakeCtx:
            log = FakeLog()

        monkeypatch.setattr("holon_coherence.proxy.wire_log.ctx", FakeCtx())
        log_telemetry("ctx log test")
        assert "ctx log test" in FakeCtx.log.messages

    def test_estimate_chars_deep(self) -> None:
        assert estimate_chars(None, max_depth=0) == 0
        assert estimate_chars(42) == 0
        assert estimate_chars("hello") == 5
        assert estimate_chars(["a", "bc"]) == 3
        assert estimate_chars({"system": "sys", "messages": ["m1", "m2"]}) == 3 + 2 + 2


class TestSSEReassemblyEdgeCases:
    def test_gemini_candidate_string_and_parts(self) -> None:
        stream = _sse(
            {"candidates": ["string_candidate"]},
            {"candidates": [{"content": "string_content"}]},
            {"candidates": [{"content": {"parts": ["string_part"]}}]},
        )
        counts = extract_sse_token_counts(stream, {}, "gemini")
        assert counts.output_tokens > 0

    def test_token_counts_exception_fallback(self) -> None:
        counts = extract_token_counts({"prompt": "req"}, {"usage": 12345}, "anthropic")
        assert counts.input_tokens > 0

    def test_openai_tool_calls_consecutive_and_unclosed(self) -> None:
        stream = _sse(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "f1", "arguments": "1"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 1, "function": {"name": "f2", "arguments": "2"}}]}}]},
        )
        content = extract_sse_content(stream, "openai")
        assert "f1(1)" in content
        assert "f2(2)" in content

    def test_gemini_function_call_str_args(self) -> None:
        stream = _sse({"candidates": [{"content": {"parts": [{"functionCall": {"name": "run", "args": "raw_str"}}]}}]})
        counts = extract_sse_token_counts(stream, {}, "gemini")
        assert counts.output_tokens > 0

    def test_sse_token_counts_malformed_lines_and_non_dicts(self) -> None:
        stream = "\n".join(["data: 123", "data: not_json", "not_data_line", ""])
        counts = extract_sse_token_counts(stream, {}, "openai")
        assert counts.output_tokens == 0

    def test_intercept_request_stats_unknown_provider_warning(self) -> None:
        interceptor = MITMProxyInterceptor()
        res = interceptor.intercept_request_with_stats("https://unknown.host/api", {"data": 1})
        assert res == ({"data": 1}, None, None)

    def test_intercept_request_backward_compatible_2tuple(self) -> None:
        interceptor = MITMProxyInterceptor()
        res = interceptor.intercept_request("https://api.openai.com/v1/chat/completions", {"messages": []})
        assert isinstance(res, tuple)
        assert len(res) == 2

    def test_get_header_case_insensitive_get_only(self) -> None:
        class OnlyGet:
            def get(self, key: str) -> str | None:
                return "get_val" if key == "X-Target" else None

        assert get_header_case_insensitive(OnlyGet(), "X-Target") == "get_val"

    def test_log_telemetry_ctx_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class ThrowingLog:
            def info(self, msg: str) -> None:
                raise RuntimeError("ctx error")

        class FakeCtx:
            log = ThrowingLog()

        monkeypatch.setattr("holon_coherence.proxy.wire_log.ctx", FakeCtx())
        log_telemetry("should fall back")

    def test_shutdown_wire_logs_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        executor = _get_wire_log_executor()
        monkeypatch.setattr(executor, "shutdown", lambda **kw: (_ for _ in ()).throw(RuntimeError("shutdown error")))
        shutdown_wire_logs()

    def test_write_transaction_sync_failure(self) -> None:
        _write_transaction_sync({"turn_id": 1}, "/nonexistent/directory/that/cannot/be/created/root")

    def test_dump_flow_transaction_exception_logged(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow()
        flow.request = cast(Any, None)
        addon._dump_flow_transaction(flow, resp_data={})

    def test_request_cleaner_log_branch(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        req = {
            "messages": [
                {"role": "user", "content": "run task"},
                {"role": "assistant", "content": "ok", "tool_calls": [{"id": "c1", "function": {"name": "f"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "output"},
                {"role": "assistant", "content": "ok2", "tool_calls": [{"id": "c2", "function": {"name": "f"}}]},
                {"role": "tool", "tool_call_id": "c2", "content": "output"},
            ]
        }
        flow = MockFlow(request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req)))
        addon.request(flow)
        assert flow.cleaner_result is not None

    def test_request_exception_handling(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow(request=MockRequest(url="https://api.openai.com/v1/chat/completions", text='{"test": 1}'))
        monkeypatch.setattr(
            addon.interceptor,
            "intercept_request_with_stats",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        addon.request(flow)

    def test_request_survives_unexpected_cache_error_at_guarded_boundary(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow(request=MockRequest(url="https://api.openai.com/v1/chat/completions", text='{"test": 1}'))
        monkeypatch.setattr(
            addon.interceptor.cache_store, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        addon.request(flow)
        assert any(record.exc_info and isinstance(record.exc_info[1], RuntimeError) for record in caplog.records)

    def test_responseheaders_no_callable_existing_stream(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow(response=MockResponse(headers={"Content-Type": "text/event-stream"}, stream="not_callable"))
        flow.provider = "openai"
        addon.responseheaders(flow)
        assert callable(flow.response.stream)
        out = flow.response.stream(b"chunk")
        assert out == b"chunk"

    def test_response_exception_handling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow(request=MockRequest(), response=MockResponse())
        flow.provider = "openai"
        monkeypatch.setattr(flow.response, "get_text", lambda: (_ for _ in ()).throw(RuntimeError("response error")))
        addon.response(flow)

    def test_response_non_200_unparseable(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text="raw text not json"),
            response=MockResponse(status_code=500, text="raw error text"),
        )
        flow.provider = "openai"
        addon.response(flow)
        flush_wire_logs()
