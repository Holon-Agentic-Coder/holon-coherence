from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.host_local import LocalTarget, encode_declared_servers, expand_equivalence_class
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.steps import REQUEST_PRELUDE
from holon_coherence.proxy.steps.base import Outcome, RequestContext, run_steps
from holon_coherence.proxy.steps.route_local_target import route_local_target
from holon_coherence.proxy_capability import CAPABILITY_PATH

PROXY_PORT = 8080
OLLAMA = LocalTarget("localhost", 11434)
CLOUD_HOSTS = ("api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com")
GATEWAY_IP = "172.17.0.1"


class _StubRequest:
    def __init__(self, host: str, port: int, path: str, **attrs: Any) -> None:
        self.host = host
        self.port = port
        self.path = path
        self.method: str = attrs.pop("method", "POST")
        self.scheme: str = attrs.pop("scheme", "https")
        headers: dict[str, str] | None = attrs.pop("headers", None)
        self.headers = dict(headers) if headers is not None else {"Host": host}
        self._text: str = attrs.pop("text", "{}")

    @property
    def pretty_host(self) -> str:
        return self.host

    @property
    def pretty_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}{self.path}"

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text


def _flow(request: _StubRequest) -> SimpleNamespace:
    return SimpleNamespace(id="flow-refusal", request=request, response=None)


def _declare_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    group = (OLLAMA, *(t for t in expand_equivalence_class(OLLAMA) if t != OLLAMA))
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers((group,)))


@pytest.fixture
def addon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "wire"))
    for var in (
        "HOLON_HOST_LOCAL_HOSTS",
        "HOLON_PROXY_PORT",
        "HOLON_PASSIVE_MONITORING",
        "HOLON_WIRE_LOG_BASE_DIR",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(
        importlib.import_module("holon_coherence.proxy.steps.route_local_target"), "in_container", lambda: False
    )
    for mod in (
        "holon_coherence.proxy.addon",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.steps.apply_cache",
        "holon_coherence.proxy.steps.record_metrics",
    ):
        monkeypatch.setattr(importlib.import_module(mod), "log_telemetry", lambda _msg: None)
    proxy = MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))
    monkeypatch.setattr(proxy, "_proxy_own_ports", lambda: (PROXY_PORT,))
    return proxy


@pytest.mark.parametrize("cloud_host", CLOUD_HOSTS)
@pytest.mark.parametrize("declared", [False, True], ids=["undeclared", "declared"])
def test_cloud_host_with_local_server_prefix_is_refused(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, cloud_host: str, declared: bool
) -> None:
    if declared:
        _declare_ollama(monkeypatch)
    path = f"{LOCAL_SERVER_PATH_PREFIX}localhost:11434/v1/chat/completions"

    direct_req = _StubRequest(cloud_host, 443, path, headers={"Host": cloud_host})
    direct_flow = _flow(direct_req)
    assert route_local_target(RequestContext.from_flow(addon, direct_flow)) is Outcome.HALT
    assert direct_flow.response is not None
    assert direct_flow.response.status_code == 421
    assert json.loads(direct_flow.response.content)["error"]["type"] == "holon_local_server_forwarding_refused"

    prelude_req = _StubRequest("127.0.0.1", PROXY_PORT, path, scheme="http", headers={"Host": cloud_host})
    prelude_flow = _flow(prelude_req)
    assert run_steps(REQUEST_PRELUDE, RequestContext.from_flow(addon, prelude_flow)) is Outcome.HALT
    assert prelude_flow.response is not None
    assert prelude_flow.response.status_code == 421
    assert addon.total_requests == 0


@pytest.mark.parametrize("cloud_host", CLOUD_HOSTS)
def test_cloud_host_with_capability_path_is_refused(addon: MitmproxyAddon, cloud_host: str) -> None:
    req = _StubRequest(cloud_host, 443, CAPABILITY_PATH, method="GET", headers={"Host": cloud_host})
    flow = _flow(req)
    assert run_steps(REQUEST_PRELUDE, RequestContext.from_flow(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 421
    assert json.loads(flow.response.content)["error"]["type"] == "holon_capability_forwarding_refused"
    assert addon.total_requests == 0


@pytest.mark.parametrize(
    ("cloud_host", "path", "body"),
    [
        (
            "api.openai.com",
            "/v1/chat/completions",
            {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        ),
        (
            "api.anthropic.com",
            "/v1/messages",
            {"model": "claude-3-5-sonnet", "messages": [{"role": "user", "content": "hi"}]},
        ),
        (
            "generativelanguage.googleapis.com",
            "/v1beta/models/gemini-pro:generateContent",
            {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]},
        ),
    ],
)
def test_ordinary_cloud_requests_continue_unchanged(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, cloud_host: str, path: str, body: dict[str, Any]
) -> None:
    _declare_ollama(monkeypatch)
    req = _StubRequest(
        cloud_host,
        443,
        path,
        headers={"Host": cloud_host, "Authorization": "Bearer sk-cloud"},
        text=json.dumps(body),
    )
    flow = _flow(req)
    assert run_steps(REQUEST_PRELUDE, RequestContext.from_flow(addon, flow)) is Outcome.CONTINUE
    assert flow.response is None
    assert (req.host, req.port, req.path) == (cloud_host, 443, path)
    assert req.headers["Authorization"] == "Bearer sk-cloud"


@pytest.mark.parametrize("host_header", ["127.0.0.1:19999", "localhost:19999", "[::1]:19999"])
def test_undeclared_loopback_port_is_refused_in_prelude(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, host_header: str
) -> None:
    _declare_ollama(monkeypatch)
    req = _StubRequest("127.0.0.1", 19999, "/v1/chat/completions", scheme="http", headers={"Host": host_header})
    flow = _flow(req)
    assert run_steps(REQUEST_PRELUDE, RequestContext.from_flow(addon, flow)) is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 421
    assert json.loads(flow.response.content)["error"]["type"] == "holon_undeclared_loopback_refused"
    assert addon.total_requests == 0


@pytest.mark.parametrize("loopback_host", ["127.0.0.1", "localhost", "::1"])
def test_undeclared_loopback_port_is_blocked_in_server_connect(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, loopback_host: str
) -> None:
    _declare_ollama(monkeypatch)
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY_IP)
    data = SimpleNamespace(server=SimpleNamespace(address=(loopback_host, 19999), error=None))
    addon.server_connect(data)
    assert data.server.address == (loopback_host, 19999)
    assert data.server.error == "Connection to undeclared loopback port blocked"


@pytest.mark.parametrize("loopback_host", ["localhost", "127.0.0.1"])
def test_declared_loopback_port_is_forwarded_and_rewritten(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, loopback_host: str
) -> None:
    _declare_ollama(monkeypatch)
    req = _StubRequest(
        loopback_host,
        11434,
        "/v1/chat/completions",
        scheme="http",
        headers={"Host": f"{loopback_host}:11434"},
        text=json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}]}),
    )
    flow = _flow(req)
    assert run_steps(REQUEST_PRELUDE, RequestContext.from_flow(addon, flow)) is Outcome.CONTINUE
    assert flow.response is None

    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY_IP)
    data = SimpleNamespace(server=SimpleNamespace(address=(loopback_host, 11434), error=None))
    addon.server_connect(data)
    assert data.server.address == (GATEWAY_IP, 11434)
    assert data.server.error is None
