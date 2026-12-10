from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, cast

import pytest

from holon_coherence.payload_cleaner import CleaningResult
from holon_coherence.proxy.addon import MitmproxyAddon, MITMProxyInterceptor
from holon_coherence.proxy.steps.sse_tap import _MAX_SSE_BUFFER_BYTES
from holon_coherence.proxy.wire_log import flush_wire_logs

CACHE_FAILURES = [
    sqlite3.OperationalError("db locked"),
    OSError("cache dir gone"),
    ValueError("bad json"),
    TypeError("unhashable"),
]


def _raising(exc: Exception) -> Any:
    def raiser(*_args: object, **_kwargs: object) -> None:
        raise exc

    return raiser


def _sse(*payloads: dict[str, Any] | str, prefix: str = "data: ") -> str:
    rendered = []
    for payload in payloads:
        body = payload if isinstance(payload, str) else json.dumps(payload)
        rendered.append(f"{prefix}{body}")
    return "\n".join(rendered)


class _FakeServer:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.address = address
        self.error: str | None = None


class _FakeHookData:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.server = _FakeServer(address)


class MockRequest:
    def __init__(
        self,
        url: str = "https://api.openai.com/v1/chat/completions",
        headers: dict[str, str] | None = None,
        text: str = "",
    ) -> None:
        self.pretty_url = url
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}
        self._text = text

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text


class MockResponse:
    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        text: str = "",
        stream: object = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}
        self._text = text
        self.stream = stream

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text

    @classmethod
    def make(cls, status_code: int = 200, content: bytes = b"", headers: dict[str, str] | None = None) -> MockResponse:
        return cls(status_code=status_code, headers=headers or {}, text=content.decode("utf-8"))


class MockFlow:
    def __init__(
        self,
        request: MockRequest | None = None,
        response: MockResponse | None = None,
    ) -> None:
        self.id = "mock-flow-1"
        self.request: MockRequest | None = request or MockRequest()
        self.response = response or MockResponse()
        self.Response = MockResponse
        self.provider = "unknown"
        self.raw_request_data = None
        self.req_data = None
        self.cleaner_result: CleaningResult | None = None
        self.request_start_time: float | None = None
        self.response_headers_time: float | None = None
        self.first_chunk_time: float | None = None
        self.sse_chunks: list[bytes] | None = None
        self.sse_bytes = 0
        self.is_cached = False


class TestMitmAddonLifecycle:
    def test_addon_done_shuts_down_wire_logs(self) -> None:
        addon = MitmproxyAddon()
        addon.done()

    def test_proxy_own_ports_container_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        assert addon._proxy_own_ports() == (8080,)

    def test_proxy_own_ports_container_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_PROXY_PORT", "8085")
        assert addon._proxy_own_ports() == (8085,)

    def test_proxy_own_ports_container_invalid_env_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_PROXY_PORT", "invalid")
        assert addon._proxy_own_ports() == (8080,)

    def test_proxy_own_ports_non_container_uses_ctx_options(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)

        class FakeOptions:
            listen_port = 9090
            web_port = 9091

        class FakeCtx:
            options = FakeOptions()

        monkeypatch.setattr("holon_coherence.proxy.addon.ctx", FakeCtx())
        assert addon._proxy_own_ports() == (9090, 9091)

    def test_resolve_gateway(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        addon._gateway_ip = "192.168.65.254"
        assert addon._resolve_gateway() == "192.168.65.254"

        addon._gateway_ip = None
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "10.0.0.1")
        assert addon._resolve_gateway() == "10.0.0.1"
        assert addon._gateway_ip == "10.0.0.1"

    def test_server_connect_not_in_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: False)
        data = _FakeHookData(("localhost", 11434))
        addon.server_connect(data)
        assert data.server.address == ("localhost", 11434)

    def test_server_connect_no_targets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
        data = _FakeHookData(("localhost", 11434))
        addon.server_connect(data)
        assert data.server.address == ("localhost", 11434)

    def test_server_connect_in_container_rewrites(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434")
        monkeypatch.setattr(addon, "_resolve_gateway", lambda: "192.168.65.254")

        data = _FakeHookData(("localhost", 11434))
        addon.server_connect(data)
        assert data.server.address == ("192.168.65.254", 11434)

    def test_server_connect_proxy_own_port_blocked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:8080")
        monkeypatch.setenv("HOLON_PROXY_PORT", "8080")
        monkeypatch.setattr(addon, "_resolve_gateway", lambda: "192.168.65.254")

        data = _FakeHookData(("127.0.0.1", 8080))
        addon.server_connect(data)
        assert data.server.error == "Connection to proxy's own port blocked"

    def test_server_connect_gateway_unresolved_warns_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434")
        monkeypatch.setattr(addon, "_resolve_gateway", lambda: None)

        data = _FakeHookData(("localhost", 11434))
        addon.server_connect(data)
        assert addon._warned_gateway is True

    def test_request_missing_request(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow()
        flow.request = None
        addon.request(flow)
        assert addon.total_requests == 0

    def test_request_unknown_provider(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow(request=MockRequest(url="https://api.github.com/repos", text="{}"))
        addon.request(flow)
        assert flow.provider == "unknown"
        assert addon.total_requests == 0

    def test_request_non_json_body(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow(request=MockRequest(url="https://api.openai.com/v1/chat/completions", text="not a json body"))
        addon.request(flow)
        assert flow.provider == "openai"
        assert addon.total_requests == 1

    def test_request_passive_monitoring(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "1")
        addon = MitmproxyAddon()
        req_payload = {"messages": [{"role": "user", "content": "hi"}]}
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload))
        )
        addon.request(flow)
        assert flow.provider == "openai"
        assert flow.cleaner_result is None
        assert flow.req_data == req_payload
        assert not flow.is_cached

    def test_request_cache_miss_cleans_and_forwards(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        req_payload = {
            "model": "gpt-4",
            "messages": [
                {"role": "user", "content": "hello world"},
                {"role": "assistant", "content": "hi", "tool_calls": [{"id": "1", "function": {"name": "test"}}]},
                {"role": "tool", "tool_call_id": "1", "content": "tool output result"},
            ],
        }
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload))
        )
        addon.request(flow)
        assert flow.provider == "openai"
        assert flow.req_data is not None
        assert flow.is_cached is False
        assert flow.cleaner_result is not None

    def test_request_cache_hit_synthesizes_response(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        req_payload = {"model": "gpt-4", "messages": [{"role": "user", "content": "hello cached"}]}
        addon.interceptor.cache_store.put(
            req_payload, {"choices": [{"message": {"content": "I am cached"}}]}, provider="openai"
        )

        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload))
        )
        addon.request(flow)
        assert flow.is_cached is True
        assert addon.cache_hits == 1
        assert flow.response is not None
        assert flow.response.status_code == 200
        assert flow.response.headers["X-Holon-Cache-Hit-Rate"] == "1.0000"
        assert flow.response.headers["X-Holon-TTFT-Ms"] == "0.00"
        flush_wire_logs()

    def test_request_custom_intercept_request_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        addon = MitmproxyAddon()

        def custom_intercept(endpoint: str, request_json: dict[str, Any]) -> tuple[dict[str, Any], None]:
            return {"custom": True}, None

        monkeypatch.setattr(addon.interceptor, "intercept_request", custom_intercept)
        req_payload = {"messages": [{"role": "user", "content": "hi"}]}
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload))
        )
        addon.request(flow)
        assert flow.req_data == {"custom": True}

    def test_responseheaders_unknown_provider(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow()
        flow.provider = "unknown"
        addon.responseheaders(flow)
        assert flow.response_headers_time is None

    def test_responseheaders_non_sse(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow(response=MockResponse(headers={"Content-Type": "application/json"}))
        flow.provider = "openai"
        addon.responseheaders(flow)
        assert flow.response_headers_time is not None
        assert flow.sse_chunks is None

    def test_responseheaders_sse_stream_wrapper_and_limit(self) -> None:
        addon = MitmproxyAddon()
        existing_calls = []

        def existing_stream(chunk: bytes) -> bytes:
            existing_calls.append(chunk)
            return chunk

        flow = MockFlow(
            response=MockResponse(headers={"Content-Type": "text/event-stream; charset=utf-8"}, stream=existing_stream)
        )
        flow.provider = "openai"
        addon.responseheaders(flow)
        assert flow.sse_chunks == []
        assert callable(flow.response.stream)

        c1 = b"data: 1\n\n"
        out1 = flow.response.stream(c1)
        assert out1 == c1
        assert flow.first_chunk_time is not None
        assert flow.sse_chunks == [c1]
        assert existing_calls == [c1]

        flow.sse_bytes = _MAX_SSE_BUFFER_BYTES + 1
        overflow_chunk = b"overflow"
        flow.response.stream(overflow_chunk)
        assert len(flow.sse_chunks) == 1

    def test_responseheaders_with_dict_headers(self) -> None:
        addon = MitmproxyAddon()
        flow = MockFlow()
        flow.provider = "gemini"
        flow.response = MockResponse()
        flow.response.headers = {"content-type": "text/event-stream"}
        addon.responseheaders(flow)
        assert flow.sse_chunks == []

    def test_response_early_return_conditions(self) -> None:
        addon = MitmproxyAddon()
        flow1 = MockFlow()
        flow1.request = None
        addon.response(flow1)

        flow2 = MockFlow()
        flow2.response = cast(MockResponse, None)
        addon.response(flow2)

        flow3 = MockFlow()
        flow3.provider = "unknown"
        addon.response(flow3)

        flow4 = MockFlow()
        flow4.provider = "openai"
        flow4.is_cached = True
        addon.response(flow4)

    def test_response_200_json(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        req_payload = {"messages": [{"role": "user", "content": "testing 200"}]}
        resp_payload = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload)),
            response=MockResponse(status_code=200, text=json.dumps(resp_payload)),
        )
        flow.provider = "openai"
        flow.request_start_time = time.perf_counter() - 0.1
        flow.response_headers_time = time.perf_counter() - 0.05
        addon.response(flow)

        assert flow.response.headers["X-Holon-Cache-Hit-Rate"] == "0.0000"
        assert "X-Holon-TTFT-Ms" in flow.response.headers
        flush_wire_logs()

    def test_response_200_sse(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        req_payload = {"messages": [{"role": "user", "content": "stream test"}]}
        sse_text = _sse(
            {"choices": [{"delta": {"content": "hello "}}]},
            {"choices": [{"delta": {"content": "stream"}}], "usage": {"prompt_tokens": 8, "completion_tokens": 4}},
        )
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text=json.dumps(req_payload)),
            response=MockResponse(status_code=200, headers={"Content-Type": "text/event-stream"}),
        )
        flow.provider = "openai"
        flow.sse_chunks = [sse_text.encode("utf-8")]
        flow.request_start_time = time.perf_counter() - 0.2
        flow.response_headers_time = time.perf_counter() - 0.15
        flow.first_chunk_time = time.perf_counter() - 0.1
        addon.response(flow)

        assert "X-Holon-Prefill-TPS" in flow.response.headers
        assert "X-Holon-Output-TPS" in flow.response.headers
        flush_wire_logs()

    def test_response_non_200(self, tmp_path: Path) -> None:
        addon = MitmproxyAddon(cache_dir=str(tmp_path), wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow(
            request=MockRequest(url="https://api.openai.com/v1/chat/completions", text='{"prompt":"fail"}'),
            response=MockResponse(status_code=429, text='{"error":"rate_limited"}'),
        )
        flow.provider = "openai"
        flow.request_start_time = time.perf_counter() - 0.05
        addon.response(flow)
        flush_wire_logs()

    def test_dump_flow_transaction_disabled(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("ENABLE_WIRE_LOGGING", "0")
        addon = MitmproxyAddon(wire_log_dir=str(tmp_path / "logs"))
        flow = MockFlow()
        addon._dump_flow_transaction(flow, resp_data={"test": 1})
        assert not (tmp_path / "logs").exists()

    def test_dump_flow_transaction_structure(self, tmp_path: Path) -> None:
        log_dir = str(tmp_path / "wire_logs")
        addon = MitmproxyAddon(wire_log_dir=log_dir)
        flow = MockFlow(
            request=MockRequest(
                url="https://api.anthropic.com/v1/messages?api_key=SECRET123",
                headers={"x-holon-agent-id": "agent-007", "x-holon-turn-id": "42", "authorization": "Bearer sk-1234"},
                text=json.dumps({"messages": [{"role": "user", "content": "test"}]}),
            ),
            response=MockResponse(status_code=200, text=json.dumps({"content": [{"type": "text", "text": "resp"}]})),
        )
        flow.provider = "anthropic"
        flow.cleaner_result = CleaningResult(
            payload={}, chars_saved=100, tool_outputs_omitted=2, turns_summarized=1, cache_control_injected=1
        )
        addon._dump_flow_transaction(
            flow, resp_data={"content": "test"}, status_code=200, is_hit=False, ttft=0.05, total_time=0.2
        )
        flush_wire_logs()

        jsonl_file = tmp_path / "wire_logs" / "transactions.jsonl"
        assert jsonl_file.exists()
        line = json.loads(jsonl_file.read_text().strip())
        assert line["agent_id"] == "agent-007"
        assert line["turn_id"] == 42
        assert line["provider"] == "anthropic"
        assert line["delta"]["chars_saved"] == 100
        assert line["headers"]["authorization"] == "[REDACTED]"
        assert "SECRET123" not in line["endpoint"]


class TestInterceptorCore:
    def test_cache_store_property(self, tmp_path: Path) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        assert interceptor.cache_store is not None
        assert interceptor.cache_store is interceptor.cache_store

    def test_detect_provider_all_variants(self) -> None:
        interceptor = MITMProxyInterceptor()
        assert interceptor.detect_provider("https://api.anthropic.com/v1/messages") == "anthropic"
        assert interceptor.detect_provider("https://proxy/v1/messages") == "anthropic"
        assert interceptor.detect_provider("https://proxy", {"anthropic-version": "2023-06-01"}) == "anthropic"
        assert interceptor.detect_provider("https://proxy", {"anthropic_version": "2023-06-01"}) == "anthropic"
        assert interceptor.detect_provider("https://proxy", {"system": "you are helpful"}) == "anthropic"

        assert interceptor.detect_provider("https://generativelanguage.googleapis.com/v1/models") == "gemini"
        assert interceptor.detect_provider("https://test.generativelanguage.googleapis.com") == "gemini"
        assert interceptor.detect_provider("https://proxy/v1/gemini-pro") == "gemini"
        assert interceptor.detect_provider("https://proxy/v1/models/gemini:generateContent") == "gemini"
        assert interceptor.detect_provider("https://proxy/v1/models/gemini:streamGenerateContent") == "gemini"
        assert interceptor.detect_provider("https://proxy", {"contents": []}) == "gemini"

        for prov in [
            "openai",
            "openrouter",
            "deepseek",
            "groq",
            "together",
            "mistral",
            "fireworks",
            "ollama",
            "vllm",
            "lmstudio",
            "chat/completions",
            "v1/completions",
        ]:
            assert interceptor.detect_provider(f"https://api.{prov}.com") == "openai"
        assert interceptor.detect_provider("https://proxy", {"messages": []}) == "openai"
        assert interceptor.detect_provider("https://proxy", {"prompt": "test"}) == "openai"

        assert interceptor.detect_provider("https://custom.api/run", {}) == "unknown"

    def test_intercept_request_with_stats_streaming_bypasses(self, tmp_path: Path) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        req = {"messages": [{"role": "user", "content": "hi"}], "stream": True}
        _cleaned, cached, stats = interceptor.intercept_request_with_stats(
            "https://api.openai.com/v1/chat/completions", req
        )
        assert cached is None
        assert stats is not None

    @pytest.mark.parametrize("exc", CACHE_FAILURES)
    def test_intercept_request_with_stats_cache_exception_bypasses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exc: Exception
    ) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        req = {"messages": [{"role": "user", "content": "hi"}]}
        monkeypatch.setattr(interceptor.cache_store, "get", _raising(exc))
        _cleaned, cached, stats = interceptor.intercept_request_with_stats(
            "https://api.openai.com/v1/chat/completions", req
        )
        assert cached is None
        assert stats is not None

    def test_intercept_request_with_stats_propagates_unexpected_cache_errors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        monkeypatch.setattr(interceptor.cache_store, "get", _raising(RuntimeError("bug")))
        with pytest.raises(RuntimeError):
            interceptor.intercept_request_with_stats(
                "https://api.openai.com/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]}
            )

    @pytest.mark.parametrize("exc", CACHE_FAILURES)
    def test_intercept_response_cache_store_failure_is_logged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, exc: Exception
    ) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        monkeypatch.setattr(interceptor.cache_store, "put", _raising(exc))
        interceptor.intercept_response(
            "https://api.openai.com/v1/chat/completions",
            {"messages": [{"role": "user", "content": "hi"}]},
            {"choices": [{"message": {"content": "ok"}}]},
            200,
        )
        assert "Cache store put failed" in caplog.text

    def test_intercept_response_propagates_unexpected_cache_errors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        monkeypatch.setattr(interceptor.cache_store, "put", _raising(RuntimeError("bug")))
        with pytest.raises(RuntimeError):
            interceptor.intercept_response(
                "https://api.openai.com/v1/chat/completions",
                {"messages": [{"role": "user", "content": "hi"}]},
                {"choices": [{"message": {"content": "ok"}}]},
                200,
            )

    def test_intercept_response_conditions(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        interceptor = MITMProxyInterceptor(cache_dir=str(tmp_path))
        req = {"messages": [{"role": "user", "content": "hi"}]}
        resp = {"choices": [{"message": {"content": "ok"}}]}

        interceptor.enable_caching = False
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", req, resp, 200)

        interceptor.enable_caching = True
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", {"stream": True}, resp, 200)
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", req, resp, 500)
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", req, {"error": "bad"}, 200)
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", req, {"type": "error"}, 200)

        monkeypatch.setattr(
            interceptor.cache_store,
            "put",
            lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("db locked")),
        )
        interceptor.intercept_response("https://api.openai.com/v1/chat/completions", req, resp, 200)
