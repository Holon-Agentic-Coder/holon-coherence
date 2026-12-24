from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.steps.base import Outcome, ProxyAddon, RequestContext
from holon_coherence.proxy.steps.route_local_target import route_local_target
from tests.recorder import Recorder

ROUTE_MODULE = "holon_coherence.proxy.steps.route_local_target"
LOCAL_TARGET = "localhost:11434"
GEMINI_PATH = "/v1internal:streamGenerateContent"
GEMINI_BODY = json.dumps({"contents": [{"role": "user", "parts": [{"text": "project secret"}]}]})

CLOUD_MODEL_HOSTS = [
    "cloudcode-pa.googleapis.com",
    "daily-cloudcode-pa.googleapis.com",
    "generativelanguage.googleapis.com",
    "us-central1-aiplatform.googleapis.com",
]


class _StubRequest:
    def __init__(self, host: str, pretty_host: str | None = None, port: int = 443, scheme: str = "https") -> None:
        self.host = host
        self.pretty_host = host if pretty_host is None else pretty_host
        self.port = port
        self.scheme = scheme
        self.path = GEMINI_PATH
        self.method = "POST"
        self.headers: dict[str, str] = {"Content-Type": "application/json"}
        self.pretty_url = f"{scheme}://{self.pretty_host}:{port}{GEMINI_PATH}"
        self.text = GEMINI_BODY

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


def _flow(request: _StubRequest) -> SimpleNamespace:
    return SimpleNamespace(id="flow-1", request=request, response=None)


class _StubAddon:
    def __init__(self, own_ports: tuple[int, ...] = (8080,)) -> None:
        self.own_ports = own_ports

    def _proxy_own_ports(self) -> tuple[int, ...]:
        return self.own_ports


def _ctx(flow: SimpleNamespace) -> RequestContext:
    return RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), flow)


def _snapshot(request: _StubRequest) -> tuple[str, str, int, str, str, str]:
    return (request.host, request.pretty_host, request.port, request.scheme, request.path, request.text)


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
    for var in ("HOLON_HOST_LOCAL_HOSTS", "HOLON_PROXY_PORT", "HOLON_PASSIVE_MONITORING", "HOLON_WIRE_LOG_BASE_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: False)


@pytest.fixture
def local_target_declared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", LOCAL_TARGET)


@pytest.mark.usefixtures("local_target_declared")
@pytest.mark.parametrize("host", CLOUD_MODEL_HOSTS)
def test_cloud_model_request_passes_unchanged_while_local_target_held(host: str) -> None:
    request = _StubRequest(host)
    before = _snapshot(request)
    flow = _flow(request)
    assert route_local_target(_ctx(flow)) is Outcome.CONTINUE
    assert flow.response is None
    assert _snapshot(request) == before


@pytest.mark.usefixtures("local_target_declared")
def test_request_to_proxy_own_port_is_still_rewritten_to_local_target() -> None:
    request = _StubRequest("127.0.0.1.nip.io", port=8080, scheme="https")
    flow = _flow(request)
    assert route_local_target(_ctx(flow)) is Outcome.CONTINUE
    assert flow.response is None
    assert (request.host, request.port, request.scheme) == ("localhost", 11434, "http")


@pytest.mark.usefixtures("local_target_declared")
def test_addon_pipeline_forwards_cloud_model_request_while_local_target_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    telemetry = Recorder.returning(None)
    for mod in (
        "holon_coherence.proxy.addon",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.steps.apply_cache",
        "holon_coherence.proxy.steps.record_metrics",
    ):
        monkeypatch.setattr(importlib.import_module(mod), "log_telemetry", telemetry)
    addon = MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))
    intercept = Recorder.returning(None)
    monkeypatch.setattr(addon.interceptor, "intercept_request_with_stats", intercept)
    monkeypatch.setattr(addon.interceptor, "intercept_request", intercept)
    request = _StubRequest("cloudcode-pa.googleapis.com")
    request.path = "/v1internal:generateContent"
    flow = _flow(request)
    addon.request(flow)
    assert flow.response is None
    assert (request.host, request.pretty_host, request.port, request.scheme) == (
        "cloudcode-pa.googleapis.com",
        "cloudcode-pa.googleapis.com",
        443,
        "https",
    )
