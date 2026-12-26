from __future__ import annotations

import importlib
import json
import logging
from types import SimpleNamespace
from typing import Any, cast

import pytest

from holon_coherence.payload_cleaner import CleaningResult
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.steps import (
    FAILURE_POLICY,
    REQUEST_GUARDED,
    REQUEST_POLICY,
    REQUEST_PRELUDE,
    RESPONSE_FAILURE,
    RESPONSE_SUCCESS,
    SUCCESS_POLICY,
)
from holon_coherence.proxy.steps.apply_cache import serve_cached, store_response
from holon_coherence.proxy.steps.base import (
    ErrorPolicy,
    Outcome,
    RequestContext,
    ResponseContext,
    StepSpec,
    run_guarded,
    run_steps,
)
from holon_coherence.proxy.steps.clean_payload import clean_payload, snapshot_request
from holon_coherence.proxy.steps.identify_provider import identify_provider, parse_request_body
from holon_coherence.proxy.steps.route_local_target import adapt_local_protocol, route_local_target
from holon_coherence.proxy.steps.serve_capability import serve_capability
from holon_coherence.proxy.steps.serve_dashboard import (
    _resolve_confined_wire_log_dir,
    serve_dashboard,
    serve_html,
    serve_metrics,
    serve_mode,
)
from holon_coherence.proxy.steps.wire_record import (
    WireTransaction,
    _content,
    _delta,
    _timing,
    build_wire_record,
)
from holon_coherence.proxy_capability import CAPABILITY_PATH, supports_local_server_names


class _Req:
    def __init__(self, url: str = "https://api.openai.com/v1/chat/completions", text: str = "", **attrs: Any):
        self.pretty_url = url
        self.headers: dict[str, str] = attrs.pop("headers", {})
        self._text = text
        for key, value in attrs.items():
            setattr(self, key, value)

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text


def _flow(**req_attrs: Any) -> SimpleNamespace:
    return SimpleNamespace(id="f-1", request=_Req(**req_attrs), response=None)


@pytest.fixture
def addon(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
    for name in (
        "HOLON_PASSIVE_MONITORING",
        "COHERENCE_TOKEN_REDUCTION",
        "HOLON_HOST_LOCAL_HOSTS",
        "HOLON_COHERENCE_API_TOKEN",
        "HOLON_COHERENCE_WEB_PASSWORD",
        "HOLON_WIRE_LOG_BASE_DIR",
    ):
        monkeypatch.delenv(name, raising=False)
    for mod in (
        "holon_coherence.proxy.addon",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.steps.apply_cache",
        "holon_coherence.proxy.steps.record_metrics",
    ):
        monkeypatch.setattr(importlib.import_module(mod), "log_telemetry", lambda _msg: None)
    return MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))


def _req_ctx(addon: MitmproxyAddon, flow: Any, **fields: Any) -> RequestContext:
    ctx = RequestContext.from_flow(addon, flow)
    for key, value in fields.items():
        setattr(ctx, key, value)
    return ctx


def test_request_pipeline_order_is_frozen() -> None:
    assert [(s.name, s.mode) for s in REQUEST_PRELUDE + REQUEST_GUARDED] == [
        ("serve_capability", "always"),
        ("serve_dashboard", "always"),
        ("record_server_scope", "always"),
        ("route_local_target", "always"),
        ("parse_request_body", "always"),
        ("identify_provider", "always"),
        ("adapt_local_protocol", "always"),
        ("snapshot_request", "always"),
        ("passthrough_payload", "passive"),
        ("clean_payload", "active"),
        ("serve_cached", "active"),
    ]


def test_response_pipeline_order_is_frozen() -> None:
    assert [(s.name, s.mode) for s in RESPONSE_SUCCESS] == [
        ("load_request", "always"),
        ("load_response", "always"),
        ("require_payloads", "always"),
        ("store_response", "active"),
        ("compute_telemetry", "always"),
        ("inject_miss_headers", "always"),
        ("log_miss_telemetry", "always"),
        ("dump_miss_transaction", "always"),
        ("record_response_metrics", "always"),
    ]
    assert [s.name for s in RESPONSE_FAILURE] == ["record_failure"]


def test_prelude_is_unguarded_and_only_runner_branches_on_mode() -> None:
    assert all(s.mode == "always" for s in REQUEST_PRELUDE)
    assert {s.mode for s in REQUEST_GUARDED} == {"always", "active", "passive"}


class _Ctx:
    def __init__(self, passive: bool) -> None:
        self._passive = passive
        self.passive_reads = 0
        self.url = "https://example.test/v1"
        self.trace: list[str] = []

    @property
    def passive(self) -> bool:
        self.passive_reads += 1
        return self._passive


def _recorder(name: str, outcome: Outcome = Outcome.CONTINUE) -> StepSpec[_Ctx]:
    def fn(ctx: _Ctx) -> Outcome:
        ctx.trace.append(name)
        return outcome

    return StepSpec(name, fn)


@pytest.mark.parametrize(("passive", "expected"), [(True, ["a", "p", "z"]), (False, ["a", "x", "z"])])
def test_passive_gate_selects_steps(passive: bool, expected: list[str]) -> None:
    steps = (
        _recorder("a"),
        StepSpec("p", _recorder("p").fn, mode="passive"),
        StepSpec("x", _recorder("x").fn, mode="active"),
        _recorder("z"),
    )
    ctx = _Ctx(passive)
    assert run_steps(steps, ctx) is Outcome.CONTINUE
    assert ctx.trace == expected


def test_halt_stops_the_run_and_always_steps_never_read_passive() -> None:
    ctx = _Ctx(False)
    steps = (_recorder("a"), _recorder("stop", Outcome.HALT), StepSpec("x", _recorder("x").fn, mode="active"))
    assert run_steps(steps, ctx) is Outcome.HALT
    assert ctx.trace == ["a", "stop"]
    assert ctx.passive_reads == 0


def test_request_context_evaluates_passive_once(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    def fake_is_flow_passive(flow: Any, default_passive: bool | None = None) -> bool:
        calls.append(flow)
        return True

    monkeypatch.setattr("holon_coherence.proxy.steps.base.is_flow_passive", fake_is_flow_passive)
    ctx = _req_ctx(addon, _flow())
    assert ctx.passive is True
    assert ctx.passive is True
    assert len(calls) == 1


def test_snapshot_halt_skips_passive_evaluation(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: Any, **_kwargs: Any) -> bool:
        raise AssertionError("passive must not be evaluated for bodiless requests")

    monkeypatch.setattr("holon_coherence.proxy.steps.base.is_flow_passive", explode)
    ctx = _req_ctx(addon, _flow(), data=None)
    assert run_steps(REQUEST_GUARDED, ctx) is Outcome.HALT


def _raiser(exc: Exception) -> StepSpec[_Ctx]:
    def fn(_ctx: _Ctx) -> Outcome:
        raise exc

    return StepSpec("boom", fn)


@pytest.mark.parametrize(
    ("policy", "exc", "level", "message"),
    [
        (
            REQUEST_POLICY,
            json.JSONDecodeError("bad", "x", 0),
            logging.DEBUG,
            "Non-JSON request body for endpoint https://example.test/v1: bad: line 1 column 1 (char 0)",
        ),
        (
            REQUEST_POLICY,
            RuntimeError("kaput"),
            logging.ERROR,
            "Mitmproxy request intercept error for endpoint: https://example.test/v1",
        ),
        (
            SUCCESS_POLICY,
            json.JSONDecodeError("bad", "x", 0),
            logging.DEBUG,
            "Non-JSON request/response body for endpoint https://example.test/v1: bad: line 1 column 1 (char 0)",
        ),
        (
            SUCCESS_POLICY,
            ValueError("kaput"),
            logging.ERROR,
            "Mitmproxy response intercept error for endpoint: https://example.test/v1",
        ),
        (
            FAILURE_POLICY,
            json.JSONDecodeError("bad", "x", 0),
            logging.DEBUG,
            "Failed to record non-200 wire transaction: bad: line 1 column 1 (char 0)",
        ),
        (FAILURE_POLICY, RuntimeError("kaput"), logging.DEBUG, "Failed to record non-200 wire transaction: kaput"),
    ],
)
def test_error_policies_route_to_the_right_level(
    policy: ErrorPolicy, exc: Exception, level: int, message: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="holon_coherence.proxy.addon")
    run_guarded((_raiser(exc),), _Ctx(False), policy)
    records = [r for r in caplog.records if r.name == "holon_coherence.proxy.addon"]
    assert [(r.levelno, r.getMessage()) for r in records] == [(level, message)]
    assert (records[0].exc_info is not None) is (level == logging.ERROR)


def test_serve_mode_falls_through_for_put(addon: MitmproxyAddon) -> None:
    flow = _flow(url="http://127.0.0.1:8080/holon/api/mode", method="PUT", path="/holon/api/mode")
    ctx = _req_ctx(addon, flow)
    assert serve_mode(ctx) is Outcome.CONTINUE
    assert flow.response is None


def test_route_local_target_without_targets_is_noop(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: False)
    monkeypatch.setattr(
        importlib.import_module("holon_coherence.proxy.steps.route_local_target"), "in_container", lambda: False
    )
    monkeypatch.setattr("holon_coherence.proxy.addon.ctx", None)
    flow = _flow(url="http://localhost:8080/v1/chat/completions", host="localhost", port=8080, scheme="http")
    ctx = _req_ctx(addon, flow)
    assert route_local_target(ctx) is Outcome.CONTINUE
    assert (flow.request.host, flow.request.port, flow.request.scheme) == ("localhost", 8080, "http")
    assert ctx.url == "http://localhost:8080/v1/chat/completions"


def test_identify_provider_unknown_halts_without_counting(addon: MitmproxyAddon) -> None:
    flow = _flow(url="https://example.com/upload")
    ctx = _req_ctx(addon, flow, data={"file": "x"})
    assert identify_provider(ctx) is Outcome.HALT
    assert addon.total_requests == 0
    assert addon.metrics.to_dict()["total_requests"] == 0
    assert not hasattr(flow, "provider")


def test_snapshot_request_deep_copies(addon: MitmproxyAddon) -> None:
    data = {"messages": [{"role": "user", "content": "x"}]}
    flow = _flow()
    ctx = _req_ctx(addon, flow, data=data)
    assert snapshot_request(ctx) is Outcome.CONTINUE
    assert flow.raw_request_data == data
    assert flow.raw_request_data is not data
    assert flow.raw_request_data["messages"] is not data["messages"]


def test_clean_payload_local_fixup_zeroes_cache_control(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    res = CleaningResult(payload={}, chars_saved=0, cache_control_injected=3)
    cleaned = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    monkeypatch.setattr(addon.interceptor, "intercept_request_with_stats", lambda url, data: (cleaned, None, res))
    flow = _flow(url="http://localhost:11434/v1/messages")
    ctx = _req_ctx(addon, flow, data=dict(cleaned), is_local=True)
    assert clean_payload(ctx) is Outcome.CONTINUE
    assert res.cache_control_injected == 0
    assert flow.cleaner_result is res
    assert json.loads(flow.request.get_text()) == flow.req_data
    assert ctx.clean_res is res
    assert ctx.cached_resp is None


def test_serve_cached_without_cached_response_continues(addon: MitmproxyAddon) -> None:
    flow = _flow()
    ctx = _req_ctx(addon, flow, cached_resp=None, provider="openai")
    assert serve_cached(ctx) is Outcome.CONTINUE
    assert addon.cache_hits == 0
    assert flow.response is None


def test_store_response_skipped_for_sse(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(addon.interceptor, "intercept_response", lambda *a, **k: calls.append((a, k)))
    flow = _flow()
    ctx = ResponseContext(addon=addon, flow=flow, url="u", provider="openai", req_data={}, resp_data="data: x")
    ctx.is_sse = True
    store_response(ctx)
    assert calls == []
    ctx.is_sse = False
    store_response(ctx)
    assert calls == [(("u", {}, "data: x"), {"status_code": 200})]


def test_delta_without_clean_result_uses_char_difference() -> None:
    raw = {"a": "x" * 10}
    cleaned = {"a": "x"}
    assert _delta(raw, cleaned, None) == {
        "raw_chars": len(json.dumps(raw)),
        "cleaned_chars": len(json.dumps(cleaned)),
        "chars_saved": 9,
        "tool_outputs_omitted": 0,
        "turns_summarized": 0,
        "cache_control_injected": 0,
    }


def test_delta_with_clean_result_reports_cleaner_counters() -> None:
    res = CleaningResult(
        payload={}, chars_saved=5, tool_outputs_omitted=1, turns_summarized=2, cache_control_injected=3
    )
    assert _delta({}, {}, res) == {
        "raw_chars": 0,
        "cleaned_chars": 0,
        "chars_saved": 5,
        "tool_outputs_omitted": 1,
        "turns_summarized": 2,
        "cache_control_injected": 3,
    }


def test_delta_unserialisable_payload_counts_zero() -> None:
    assert _delta({"x": object()}, {"y": 1}, None)["raw_chars"] == 0


def test_content_variants() -> None:
    assert _content({"a": 1}, "openai", is_sse=False) == {"a": 1}
    assert _content(["a"], "openai", is_sse=False) == "['a']"
    sse = 'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
    assert _content(sse, "openai", is_sse=True) == "hi"


def test_timing_rounding_and_hit_defaults() -> None:
    assert _timing(WireTransaction(is_hit=True)) == {
        "ttft_ms": 0.0,
        "total_ms": 0.0,
        "streaming": False,
        "generation_ms": None,
        "prefill_tps": None,
        "tail_prefill_tps": None,
        "decode_tps": None,
    }
    assert _timing(WireTransaction())["ttft_ms"] is None
    timing = _timing(
        WireTransaction(
            is_sse=True,
            ttft=0.123456,
            total_time=1.0004999,
            generation_time=0.5,
            prefill_tps=12.3456,
            tail_prefill_tps=1.005,
            decode_tps=99.999,
        )
    )
    assert timing == {
        "ttft_ms": round(0.123456 * 1000, 2),
        "total_ms": round(1.0004999 * 1000, 2),
        "streaming": True,
        "generation_ms": 500.0,
        "prefill_tps": 12.35,
        "tail_prefill_tps": round(1.005, 2),
        "decode_tps": 100.0,
    }


def test_wire_record_key_order_is_frozen(addon: MitmproxyAddon) -> None:
    flow = _flow(headers={"authorization": "Bearer sk-secret"})
    flow.provider = "openai"
    record = build_wire_record(addon, flow, {"ok": True}, 200, WireTransaction())
    assert list(record) == [
        "turn_id",
        "flow_id",
        "agent_id",
        "agent_role",
        "timestamp",
        "provider",
        "endpoint",
        "headers",
        "raw_request",
        "cleaned_request",
        "delta",
        "mode",
        "cache_action",
        "response",
        "timing",
    ]
    assert list(record["response"]) == ["status", "usage", "content"]
    assert list(record["response"]["usage"]) == [
        "input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ]
    assert record["headers"]["authorization"] == "[REDACTED]"


def test_dump_flow_transaction_rejects_unknown_fields_quietly(
    addon: MitmproxyAddon, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="holon_coherence.proxy.addon")
    addon._dump_flow_transaction(_flow(), resp_data={}, bogus=1)
    assert any("Failed to record flow wire transaction" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    "host",
    ["api.openai.com", "evil.com:8080", "127.0.0.1.evil.com", "localhost.evil.com", "127.0.0.1@evil.com"],
)
@pytest.mark.parametrize(
    ("path", "method", "handler"),
    [
        ("/holon", "GET", serve_html),
        ("/holon/api/metrics", "GET", serve_metrics),
        ("/_holon/metrics", "GET", serve_metrics),
        ("/holon/api/mode", "GET", serve_mode),
        ("/_holon/mode", "POST", serve_mode),
    ],
)
def test_external_host_is_never_intercepted(
    addon: MitmproxyAddon, host: str, path: str, method: str, handler: Any
) -> None:
    flow = _flow(
        url=f"http://127.0.0.1:8080{path}",
        method=method,
        path=path,
        headers={"Host": host},
    )
    ctx = _req_ctx(addon, flow)
    assert handler(ctx) is Outcome.CONTINUE
    assert serve_dashboard(ctx) is Outcome.CONTINUE
    assert flow.response is None


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "127.0.0.1:8080", "localhost", "localhost:8080", "::1", "[::1]", "[::1]:8080"],
)
def test_loopback_host_is_intercepted(addon: MitmproxyAddon, host: str) -> None:
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/metrics",
        method="GET",
        path="/holon/api/metrics",
        headers={"Host": host},
    )
    ctx = _req_ctx(addon, flow)
    assert serve_dashboard(ctx) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200


@pytest.mark.parametrize(
    ("url", "expected_outcome"),
    [
        ("http://127.0.0.1:8080/holon/api/metrics", Outcome.HALT),
        ("http://[::1]:8080/holon/api/metrics", Outcome.HALT),
        ("https://api.openai.com/holon/api/metrics", Outcome.CONTINUE),
    ],
)
def test_absent_host_header_falls_back_to_url_host(addon: MitmproxyAddon, url: str, expected_outcome: Outcome) -> None:
    flow = _flow(url=url, method="GET", path="/holon/api/metrics", headers={})
    ctx = _req_ctx(addon, flow)
    assert serve_dashboard(ctx) is expected_outcome
    if expected_outcome is Outcome.HALT:
        assert flow.response is not None and flow.response.status_code == 200
    else:
        assert flow.response is None


@pytest.mark.parametrize("path", ["/holon/api/metrics", "/_holon/metrics"])
def test_serve_metrics_omits_wildcard_cors(addon: MitmproxyAddon, path: str) -> None:
    flow = _flow(url=f"http://127.0.0.1:8080{path}", method="GET", path=path, headers={"Host": "127.0.0.1:8080"})
    ctx = _req_ctx(addon, flow)
    assert serve_metrics(ctx) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200
    header_names = {str(k).lower() for k in flow.response.headers}
    assert "access-control-allow-origin" not in header_names


@pytest.mark.parametrize("path", ["/holon/api/mode", "/_holon/mode"])
def test_mode_post_fails_closed_without_configured_token(addon: MitmproxyAddon, path: str) -> None:
    initial_wire_dir = addon.wire_log_dir
    flow = _flow(
        url=f"http://127.0.0.1:8080{path}",
        method="POST",
        path=path,
        text=json.dumps({"mode": "baseline", "wire_log_dir": "sub"}),
        headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer any-token"},
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 401
    assert addon.default_passive is False
    assert addon.wire_log_dir == initial_wire_dir


@pytest.mark.parametrize(
    "auth_header", [None, "", "Basic dXNlcjpwYXNz", "Bearer ", "Bearer wrong-token", "Bearer tok\u00e9n"]
)
def test_mode_post_rejects_invalid_bearer_token(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, auth_header: str | None
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "secret-token")
    initial_wire_dir = addon.wire_log_dir
    headers = {"Host": "127.0.0.1:8080"}
    if auth_header is not None:
        headers["Authorization"] = auth_header
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline", "wire_log_dir": "sub"}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 401
    assert addon.default_passive is False
    assert addon.wire_log_dir == initial_wire_dir


@pytest.mark.parametrize("env_var", ["HOLON_COHERENCE_API_TOKEN", "HOLON_COHERENCE_WEB_PASSWORD"])
def test_mode_post_accepts_valid_bearer_token(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, env_var: str
) -> None:
    monkeypatch.setenv(env_var, "valid-token")
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline"}),
        headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"},
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200
    assert json.loads(flow.response.get_text())["mode"] == "baseline"
    assert addon.default_passive is True


def test_mode_post_handles_non_ascii_secret_and_whitespace_token_fallback(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "   ")
    monkeypatch.setenv("HOLON_COHERENCE_WEB_PASSWORD", "s\u00e9cret-token")
    bad_flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline"}),
        headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer wrong-token"},
    )
    assert serve_mode(_req_ctx(addon, bad_flow)) is Outcome.HALT
    assert bad_flow.response is not None
    assert bad_flow.response.status_code == 401
    assert addon.default_passive is False

    ok_flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline"}),
        headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer s\u00e9cret-token"},
    )
    assert serve_mode(_req_ctx(addon, ok_flow)) is Outcome.HALT
    assert ok_flow.response is not None
    assert ok_flow.response.status_code == 200
    assert addon.default_passive is True


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost.evil.com", "null"])
@pytest.mark.parametrize("with_token", [False, True])
def test_mode_post_rejects_non_loopback_origin(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, origin: str, with_token: bool
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    headers = {"Host": "127.0.0.1:8080", "Origin": origin}
    if with_token:
        headers["Authorization"] = "Bearer valid-token"
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline"}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    assert addon.default_passive is False


@pytest.mark.parametrize("origin", [None, "http://127.0.0.1:8080", "http://localhost:8080", "http://[::1]:8080"])
def test_mode_post_allows_loopback_or_absent_origin(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, origin: str | None
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    headers = {"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"}
    if origin is not None:
        headers["Origin"] = origin
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline"}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200
    assert addon.default_passive is True


@pytest.mark.parametrize("bad_dir", ["../escape", "sub/../../escape", "/tmp/outside"])
def test_mode_post_rejects_out_of_bounds_wire_log_dir_atomically(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, bad_dir: str
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    initial_wire_dir = addon.wire_log_dir
    for target in (bad_dir, str(tmp_path / "other")):
        flow = _flow(
            url="http://127.0.0.1:8080/holon/api/mode",
            method="POST",
            path="/holon/api/mode",
            text=json.dumps({"mode": "baseline", "wire_log_dir": target}),
            headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"},
        )
        assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
        assert flow.response is not None
        assert flow.response.status_code == 400
        assert addon.default_passive is False
        assert addon.wire_log_dir == initial_wire_dir


def test_mode_post_allows_in_bounds_wire_log_dir_without_base_drift(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    base = (tmp_path / "wire").resolve()
    headers = {"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"}

    first = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline", "wire_log_dir": "run1"}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, first)) is Outcome.HALT
    assert first.response is not None and first.response.status_code == 200
    assert addon.wire_log_dir == str(base / "run1")

    second = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "optimized", "wire_log_dir": str(base / "run2")}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, second)) is Outcome.HALT
    assert second.response is not None and second.response.status_code == 200
    assert addon.wire_log_dir == str(base / "run2")


def test_mode_post_respects_wire_log_base_dir_env(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    custom_base = (tmp_path / "custom_base").resolve()
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    monkeypatch.setenv("HOLON_WIRE_LOG_BASE_DIR", str(custom_base))
    headers = {"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"}

    allowed = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"wire_log_dir": "session1"}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, allowed)) is Outcome.HALT
    assert allowed.response is not None and allowed.response.status_code == 200
    assert addon.wire_log_dir == str(custom_base / "session1")

    rejected = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"wire_log_dir": str(tmp_path / "wire" / "sub")}),
        headers=headers,
    )
    assert serve_mode(_req_ctx(addon, rejected)) is Outcome.HALT
    assert rejected.response is not None and rejected.response.status_code == 400
    assert addon.wire_log_dir == str(custom_base / "session1")


@pytest.mark.parametrize(
    ("default_passive", "expected_mode"),
    [(False, "optimized"), (True, "baseline"), (None, "baseline")],
)
def test_mode_get_prefers_explicit_default_passive_over_env(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    default_passive: bool | None,
    expected_mode: str,
) -> None:
    monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "1")
    addon.default_passive = cast(bool, default_passive)
    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="GET",
        path="/holon/api/mode",
        headers={"Host": "127.0.0.1:8080"},
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200
    assert json.loads(flow.response.get_text())["mode"] == expected_mode


def test_mode_post_rejects_unknown_tilde_user_wire_log_dir(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_API_TOKEN", "valid-token")
    initial_wire_dir = addon.wire_log_dir
    bad_dir = "~nonexistent_holon_user_xyz/logs"
    with pytest.raises(ValueError, match="Invalid wire_log_dir"):
        _resolve_confined_wire_log_dir(addon, bad_dir)

    flow = _flow(
        url="http://127.0.0.1:8080/holon/api/mode",
        method="POST",
        path="/holon/api/mode",
        text=json.dumps({"mode": "baseline", "wire_log_dir": bad_dir}),
        headers={"Host": "127.0.0.1:8080", "Authorization": "Bearer valid-token"},
    )
    assert serve_mode(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 400
    assert json.loads(flow.response.get_text()) == {"error": "Invalid wire_log_dir"}
    assert addon.default_passive is False
    assert addon.wire_log_dir == initial_wire_dir


def test_wire_record_resolves_agent_identity_from_env_with_header_precedence(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOLON_AGENT_ID", "  env-agent  ")
    monkeypatch.setenv("HOLON_ROLE", "  env-role  ")
    flow_env = _flow(headers={})
    flow_env.provider = "openai"
    record_env = build_wire_record(addon, flow_env, {"ok": True}, 200, WireTransaction())
    assert record_env["agent_id"] == "env-agent"
    assert record_env["agent_role"] == "env-role"

    flow_hdr = _flow(headers={"X-Holon-Agent-Id": "hdr-agent", "X-Holon-Agent-Role": "hdr-role"})
    flow_hdr.provider = "openai"
    record_hdr = build_wire_record(addon, flow_hdr, {"ok": True}, 200, WireTransaction())
    assert record_hdr["agent_id"] == "hdr-agent"
    assert record_hdr["agent_role"] == "hdr-role"


def test_adapt_local_protocol_resolves_model_from_settings_dynamically(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGY_MODEL", raising=False)
    monkeypatch.setenv("HOLON_LOCAL_MODEL", "  local-fallback-model  ")
    body = {"contents": [{"role": "user", "parts": [{"text": "hello"}]}]}
    flow_local = _flow(
        url="http://127.0.0.1:8080/v1beta/models/url-model:generateContent",
        path="/v1beta/models/url-model:generateContent",
        text=json.dumps(body),
    )
    ctx_local = _req_ctx(addon, flow_local, provider="gemini", is_local=True, data=dict(body))
    assert adapt_local_protocol(ctx_local) is Outcome.CONTINUE
    assert json.loads(flow_local.request.get_text())["model"] == "local-fallback-model"

    monkeypatch.setenv("AGY_MODEL", "  agy-priority-model  ")
    flow_agy = _flow(
        url="http://127.0.0.1:8080/v1beta/models/url-model:generateContent",
        path="/v1beta/models/url-model:generateContent",
        text=json.dumps(body),
    )
    ctx_agy = _req_ctx(addon, flow_agy, provider="gemini", is_local=True, data=dict(body))
    assert adapt_local_protocol(ctx_agy) is Outcome.CONTINUE
    assert json.loads(flow_agy.request.get_text())["model"] == "agy-priority-model"


class _UndecodableReq(_Req):
    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self._exc = exc

    def get_text(self) -> str:
        raise self._exc


@pytest.mark.parametrize(
    "request_obj",
    [
        _UndecodableReq(ValueError("Invalid Content-Encoding")),
        _Req(text="not json"),
        _Req(text="[" * 200_000),
    ],
    ids=["undecodable", "non_json", "too_deeply_nested"],
)
def test_parse_request_body_proxies_unparseable_bodies_unchanged(addon: MitmproxyAddon, request_obj: _Req) -> None:
    ctx = _req_ctx(addon, SimpleNamespace(id="f-1", request=request_obj, response=None))
    before = ctx.data
    assert parse_request_body(ctx) is Outcome.CONTINUE
    assert ctx.data == before


def test_parse_request_body_propagates_unexpected_errors(addon: MitmproxyAddon) -> None:
    flow = SimpleNamespace(id="f-1", request=_UndecodableReq(RuntimeError("bug")), response=None)
    with pytest.raises(RuntimeError, match="bug"):
        parse_request_body(_req_ctx(addon, flow))


def test_capability_is_answered_for_the_proxy_itself_before_any_routing(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434;127.0.0.1:8081;")
    flow = _flow(
        url=f"http://127.0.0.1:8080{CAPABILITY_PATH}", method="GET", path=CAPABILITY_PATH, host="127.0.0.1", port=8080
    )
    flow.request.headers = {"Host": "127.0.0.1:8080"}
    assert run_steps(REQUEST_PRELUDE, _req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response.status_code == 200
    assert supports_local_server_names(json.loads(flow.response.content))
    assert (flow.request.host, flow.request.port) == ("127.0.0.1", 8080)


@pytest.mark.parametrize(
    ("url", "method", "host_header"),
    [
        (f"http://127.0.0.1:8080{CAPABILITY_PATH}", "POST", "127.0.0.1:8080"),
        ("http://127.0.0.1:8080/holon/api/capabilities", "GET", "127.0.0.1:8080"),
    ],
    ids=["post", "other-path"],
)
def test_capability_step_ignores_other_requests(addon: MitmproxyAddon, url: str, method: str, host_header: str) -> None:
    path = "/" + url.split("://", 1)[1].split("/", 1)[1]
    flow = _flow(url=url, method=method, path=path, headers={"Host": host_header})
    assert serve_capability(_req_ctx(addon, flow)) is Outcome.CONTINUE
    assert flow.response is None


def test_capability_step_refuses_upstream_cloud_host(addon: MitmproxyAddon) -> None:
    flow = _flow(
        url=f"https://api.openai.com{CAPABILITY_PATH}",
        method="GET",
        path=CAPABILITY_PATH,
        headers={"Host": "api.openai.com"},
    )
    assert serve_capability(_req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403


def test_dashboard_paths_are_still_served_after_the_capability_step(addon: MitmproxyAddon) -> None:
    flow = _flow(url="http://127.0.0.1:8080/holon/api/metrics", method="GET", path="/holon/api/metrics")
    flow.request.headers = {"Host": "127.0.0.1:8080"}
    assert run_steps(REQUEST_PRELUDE, _req_ctx(addon, flow)) is Outcome.HALT
    assert flow.response.status_code == 200
    assert not supports_local_server_names(json.loads(flow.response.content))
