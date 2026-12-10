from __future__ import annotations

import ast
import copy
import importlib
import inspect
import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from holon_coherence.proxy.addon import MITMProxyInterceptor
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request
from holon_coherence.proxy.steps.base import Outcome, RequestContext, RequestInterceptor
from holon_coherence.proxy.steps.route_local_target import adapt_local_protocol, register_local_protocol_adapter

route_local_target = importlib.import_module("holon_coherence.proxy.steps.route_local_target")

GEMINI_URL = "http://127.0.0.1:11434/v1beta/models/gemini-pro:generateContent"
GEMINI_STREAM_URL = "http://127.0.0.1:11434/v1beta/models/gemini-pro:streamGenerateContent?alt=sse"
ANTHROPIC_URL = "http://127.0.0.1:11434/v1/messages"
GEMINI_BODY: dict[str, Any] = {"contents": [{"role": "user", "parts": [{"text": "hello"}]}]}
ANTHROPIC_BODY: dict[str, Any] = {
    "model": "claude-sonnet-5-5",
    "max_tokens": 64,
    "system": [{"type": "text", "text": "be brief"}],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "hello"}]}],
}


@dataclass
class _StubRequest:
    pretty_url: str
    path: str
    text: str
    headers: dict[str, str] = field(default_factory=dict)

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


@dataclass
class _StubFlow:
    request: _StubRequest
    is_gemini_bridged: bool = False


@dataclass
class _StubAddon:
    interceptor: RequestInterceptor = field(default_factory=MITMProxyInterceptor)
    metrics: CumulativeMetrics = field(default_factory=CumulativeMetrics)
    wire_log_dir: str = ""
    total_requests: int = 0
    cache_hits: int = 0
    default_passive: bool = False
    _base_wire_log_dir: str | None = None

    def _proxy_own_ports(self) -> tuple[int, ...]:
        return ()

    def _dump_flow_transaction(self, flow: Any, resp_data: Any, status_code: int = 200, **fields: Any) -> None:
        return None


@dataclass
class _Recorder:
    calls: list[RequestContext] = field(default_factory=list)

    def __call__(self, ctx: RequestContext) -> None:
        self.calls.append(ctx)


def _context(provider: str, url: str, body: dict[str, Any] | None, *, is_local: bool = True) -> RequestContext:
    path = url.split("://", 1)[-1].split("/", 1)[-1]
    request = _StubRequest(pretty_url=url, path=f"/{path}", text=json.dumps(body))
    return RequestContext(
        addon=_StubAddon(),
        flow=_StubFlow(request=request),
        url=url,
        provider=provider,
        is_local=is_local,
        data=copy.deepcopy(body),
    )


@pytest.fixture
def isolated_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        route_local_target, "_LOCAL_PROTOCOL_ADAPTERS", dict(route_local_target._LOCAL_PROTOCOL_ADAPTERS)
    )


@pytest.fixture
def local_model(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.delenv("AGY_MODEL", raising=False)
    monkeypatch.setenv("HOLON_LOCAL_MODEL", "local-test-model")
    return "local-test-model"


@pytest.mark.parametrize(("url", "streams"), [(GEMINI_URL, False), (GEMINI_STREAM_URL, True)])
def test_gemini_local_request_is_bridged_to_chat_completions(url: str, streams: bool, local_model: str) -> None:
    ctx = _context("gemini", url, GEMINI_BODY)

    assert adapt_local_protocol(ctx) is Outcome.CONTINUE

    written = json.loads(ctx.flow.request.text)
    assert ctx.flow.request.path == "/v1/chat/completions"
    assert ctx.flow.is_gemini_bridged is True
    assert written["model"] == local_model
    assert written.get("stream", False) is streams
    assert ctx.data == written


def test_anthropic_local_request_is_normalised() -> None:
    ctx = _context("anthropic", ANTHROPIC_URL, ANTHROPIC_BODY)
    reference = _context("anthropic", ANTHROPIC_URL, ANTHROPIC_BODY)
    expected, _ = normalize_anthropic_request(reference.flow, reference.data, is_local=True)

    assert adapt_local_protocol(ctx) is Outcome.CONTINUE

    assert ctx.flow.request.text == json.dumps(expected)
    assert ctx.data == expected
    assert ctx.flow.request.path == "/v1/messages"


@pytest.mark.usefixtures("isolated_adapters")
def test_registered_provider_adapter_runs_with_normalised_name() -> None:
    recorder = _Recorder()
    register_local_protocol_adapter("  AcMe-Local  ", recorder)
    ctx = _context("acme-local", ANTHROPIC_URL, {})

    assert adapt_local_protocol(ctx) is Outcome.CONTINUE

    assert recorder.calls == [ctx]
    assert recorder.calls[0] is ctx


@pytest.mark.usefixtures("isolated_adapters")
def test_registration_does_not_leak_between_tests() -> None:
    assert "acme-local" not in route_local_target._LOCAL_PROTOCOL_ADAPTERS


def test_unregistered_provider_is_untouched() -> None:
    ctx = _context("openai", ANTHROPIC_URL, ANTHROPIC_BODY)
    original_text = ctx.flow.request.text

    assert adapt_local_protocol(ctx) is Outcome.CONTINUE

    assert ctx.flow.request.text == original_text
    assert ctx.flow.request.path == "/v1/messages"
    assert ctx.data == ANTHROPIC_BODY


@pytest.mark.usefixtures("isolated_adapters")
@pytest.mark.parametrize("provider", ["gemini", "anthropic", "acme-local"])
@pytest.mark.parametrize(("is_local", "has_data"), [(False, True), (True, False)])
def test_non_local_or_dataless_request_is_untouched(provider: str, is_local: bool, has_data: bool) -> None:
    recorder = _Recorder()
    register_local_protocol_adapter("acme-local", recorder)
    body = GEMINI_BODY if provider == "gemini" else ANTHROPIC_BODY
    url = GEMINI_URL if provider == "gemini" else ANTHROPIC_URL
    ctx = _context(provider, url, body if has_data else None, is_local=is_local)
    original_text, original_path = ctx.flow.request.text, ctx.flow.request.path

    assert adapt_local_protocol(ctx) is Outcome.CONTINUE

    assert ctx.flow.request.text == original_text
    assert ctx.flow.request.path == original_path
    assert ctx.flow.is_gemini_bridged is False
    assert ctx.data == (body if has_data else None)
    assert recorder.calls == []


def _is_provider_attribute(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "provider"


def _is_string_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _string_literal_provider_comparisons(tree: ast.AST) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(map(_is_provider_attribute, operands)) and any(map(_is_string_constant, operands)):
                lines.append(node.lineno)
        elif isinstance(node, ast.Match) and _is_provider_attribute(node.subject):
            lines.extend(
                case.pattern.lineno
                for case in node.cases
                if isinstance(case.pattern, ast.MatchValue) and _is_string_constant(case.pattern.value)
            )
    return sorted(lines)


def test_route_local_target_has_no_provider_string_comparison() -> None:
    tree = ast.parse(inspect.getsource(route_local_target))
    assert _string_literal_provider_comparisons(tree) == []


def test_provider_string_comparison_detector_flags_literal_branches() -> None:
    tree = ast.parse(
        "if ctx.provider == 'gemini':\n    pass\n"
        "match ctx.provider:\n    case 'anthropic':\n        pass\n    case _:\n        pass\n"
    )
    assert _string_literal_provider_comparisons(tree) == [1, 4]


def test_register_local_protocol_adapter_is_public() -> None:
    assert "register_local_protocol_adapter" in route_local_target.__all__
