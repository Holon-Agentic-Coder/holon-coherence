from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path
from types import FunctionType, SimpleNamespace
from typing import Any, get_protocol_members

import pytest

from holon_coherence.payload_cleaner import CleaningResult
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.steps import REQUEST_GUARDED, REQUEST_PRELUDE, RESPONSE_FAILURE, RESPONSE_SUCCESS
from holon_coherence.proxy.steps.base import (
    Outcome,
    ProxyAddon,
    RequestContext,
    RequestInterceptor,
    StepSpec,
    hit_rate,
    run_steps,
)

PROXY_ADDON_MEMBERS = (
    "interceptor",
    "metrics",
    "wire_log_dir",
    "total_requests",
    "cache_hits",
    "default_passive",
    "_base_wire_log_dir",
    "_proxy_own_ports",
    "_dump_flow_transaction",
)

REQUEST_INTERCEPTOR_MEMBERS = (
    "detect_provider",
    "intercept_request_with_stats",
    "intercept_request",
    "intercept_response",
)


class _EchoInterceptor:
    def detect_provider(self, url_or_path: str, payload: dict[str, Any] | None = None) -> str:
        return "openai"

    def intercept_request_with_stats(
        self, endpoint: str, request_json: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None, CleaningResult | None]:
        return request_json, None, None

    def intercept_request(
        self, endpoint: str, request_json: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        return request_json, None

    def intercept_response(
        self,
        endpoint: str,
        request_json: dict[str, Any],
        response_json: dict[str, Any],
        status_code: int = 200,
    ) -> None:
        return None


@dataclass
class _MinimalAddon:
    default_passive: bool = False
    interceptor: RequestInterceptor = field(default_factory=_EchoInterceptor)
    metrics: CumulativeMetrics = field(default_factory=CumulativeMetrics)
    wire_log_dir: str = ""
    total_requests: int = 0
    cache_hits: int = 0
    _base_wire_log_dir: str | None = None
    dumped: list[Any] = field(default_factory=list)

    def _proxy_own_ports(self) -> tuple[int, ...]:
        return ()

    def _dump_flow_transaction(self, flow: Any, resp_data: Any, status_code: int = 200, **fields: Any) -> None:
        self.dumped.append((flow, resp_data, status_code, fields))


@pytest.fixture
def addon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
    for name in ("HOLON_PASSIVE_MONITORING", "COHERENCE_TOKEN_REDUCTION", "HOLON_HOST_LOCAL_HOSTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(importlib.import_module("holon_coherence.proxy.addon"), "log_telemetry", lambda _msg: None)
    return MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))


def _flow() -> SimpleNamespace:
    request = SimpleNamespace(
        pretty_url="https://api.openai.com/v1/chat/completions", path="/v1/chat/completions", method="POST", headers={}
    )
    return SimpleNamespace(request=request)


def count_request(ctx: RequestContext) -> Outcome:
    ctx.addon.total_requests += 1
    return Outcome.CONTINUE


def test_mitmproxy_addon_provides_every_proxy_addon_member(addon: MitmproxyAddon) -> None:
    typed: ProxyAddon = addon
    interceptor: RequestInterceptor = addon.interceptor
    assert all(hasattr(typed, name) for name in PROXY_ADDON_MEMBERS)
    assert all(hasattr(interceptor, name) for name in REQUEST_INTERCEPTOR_MEMBERS)
    assert typed._base_wire_log_dir is None
    assert get_protocol_members(ProxyAddon) == frozenset(PROXY_ADDON_MEMBERS)
    assert get_protocol_members(RequestInterceptor) == frozenset(REQUEST_INTERCEPTOR_MEMBERS)


def test_new_step_runs_against_a_minimal_proxy_addon() -> None:
    minimal = _MinimalAddon()
    ctx = RequestContext.from_flow(minimal, _flow())
    assert run_steps((StepSpec("count_request", count_request),), ctx) is Outcome.CONTINUE
    assert minimal.total_requests == 1
    assert hit_rate(minimal) == 0.0


@pytest.mark.parametrize(("default_passive", "expected"), [(True, 1), (False, 0)])
def test_mode_gate_reads_default_passive_from_a_minimal_proxy_addon(default_passive: bool, expected: int) -> None:
    minimal = _MinimalAddon(default_passive=default_passive)
    ctx = RequestContext.from_flow(minimal, _flow())
    run_steps((StepSpec("count_request", count_request, mode="passive"),), ctx)
    assert minimal.total_requests == expected


def test_every_registered_step_is_uniquely_named_after_its_function() -> None:
    request_specs = REQUEST_PRELUDE + REQUEST_GUARDED
    response_specs = RESPONSE_SUCCESS + RESPONSE_FAILURE
    names = [spec.name for spec in request_specs] + [spec.name for spec in response_specs]
    assert all(isinstance(spec.fn, FunctionType) for spec in request_specs)
    assert all(isinstance(spec.fn, FunctionType) for spec in response_specs)
    assert all(spec.name == spec.fn.__name__ for spec in request_specs)
    assert all(spec.name == spec.fn.__name__ for spec in response_specs)
    assert len(names) == len(set(names))
