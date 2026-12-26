from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.host_local import LocalTarget, encode_declared_servers, expand_equivalence_class
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.routing import is_local_target
from holon_coherence.proxy.steps import REQUEST_PRELUDE
from holon_coherence.proxy.steps.base import Outcome, RequestContext, run_steps
from holon_coherence.proxy_capability import CAPABILITY_PATH

PROXY_PORT = 18081
DECLARED_LOOPBACK_PORT = 11434
UNDECLARED_LOOPBACK_PORT = 19999
CLOUD_HOSTS = ("api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com")
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


class _Request:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        path: str,
        method: str = "POST",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.scheme = "https" if port == 443 else "http"
        self.path = path
        self.method = method
        self.headers = dict(headers or {"Host": f"[{host}]:{port}" if ":" in host else f"{host}:{port}"})
        self.text = '{"model":"m","messages":[{"role":"user","content":"secret prompt"}]}'

    @property
    def pretty_host(self) -> str:
        host_hdr = self.headers.get("Host") or self.headers.get("host") or ""
        if host_hdr:
            return host_hdr.split(":", 1)[0]
        return self.host

    @property
    def url(self) -> str:
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host_part}:{self.port}{self.path}"

    @property
    def pretty_url(self) -> str:
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host_part}:{self.port}{self.path}"

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


class _ConnectData:
    def __init__(self, host: str, port: int, sni: str | None = None) -> None:
        self.server = SimpleNamespace(address=(host, port), error=None, sni=sni)


@pytest.fixture
def addon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in (
        "HOLON_HOST_LOCAL_HOSTS",
        "HOLON_PROXY_PORT",
        "HOLON_PASSIVE_MONITORING",
        "HOLON_WIRE_LOG_BASE_DIR",
        "ENABLE_WIRE_LOGGING",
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
    proxy._host_addresses_fn = lambda: ("192.168.1.50",)
    proxy._host_name_fn = lambda: "workstation.local"
    return proxy


def _declare_loopback(monkeypatch: pytest.MonkeyPatch, port: int) -> None:
    target = LocalTarget("localhost", port)
    group = (target, *(s for s in expand_equivalence_class(target) if s != target))
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers((group,)))


def _run_prelude(addon: MitmproxyAddon, request: _Request) -> tuple[Outcome, SimpleNamespace]:
    flow = SimpleNamespace(id="flow-1", request=request, response=None)
    ctx = RequestContext.from_flow(addon, flow)
    return run_steps(REQUEST_PRELUDE, ctx), flow


@pytest.mark.parametrize("cloud_host", CLOUD_HOSTS)
@pytest.mark.parametrize(
    "endpoint",
    [
        ("POST", f"/holon-local/localhost:{DECLARED_LOOPBACK_PORT}/v1/messages"),
        ("GET", CAPABILITY_PATH),
        ("POST", CAPABILITY_PATH),
    ],
    ids=["holon-local", "capability-get", "capability-post"],
)
@pytest.mark.parametrize("with_declared", [False, True], ids=["no-local", "with-local"])
def test_cloud_host_with_internal_path_is_refused(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    cloud_host: str,
    endpoint: tuple[str, str],
    with_declared: bool,
) -> None:
    method, path = endpoint
    if with_declared:
        _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host=cloud_host,
        port=443,
        path=path,
        method=method,
        headers={"Host": cloud_host, "x-api-key": "sk-real-secret"},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    payload = json.loads(flow.response.content)
    assert payload["error"]["type"] == "holon_forwarding_refused"


@pytest.mark.parametrize(
    ("cloud_host", "path"),
    [
        ("api.anthropic.com", "/v1/messages"),
        ("api.openai.com", "/v1/chat/completions"),
        ("generativelanguage.googleapis.com", "/v1beta/models/gemini-2.5-pro:generateContent"),
    ],
)
@pytest.mark.parametrize("with_declared", [False, True], ids=["no-local", "with-local"])
def test_ordinary_cloud_request_continues_unchanged(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    cloud_host: str,
    path: str,
    with_declared: bool,
) -> None:
    if with_declared:
        _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host=cloud_host,
        port=443,
        path=path,
        method="POST",
        headers={"Host": cloud_host, "x-api-key": "sk-real-secret"},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None
    assert (req.host, req.port, req.scheme, req.path) == (cloud_host, 443, "https", path)
    assert req.headers["x-api-key"] == "sk-real-secret"


@pytest.mark.parametrize("loopback_host", LOOPBACK_HOSTS)
@pytest.mark.parametrize(
    "declared_spec",
    [None, f"localhost:{DECLARED_LOOPBACK_PORT};", "10.0.0.7:11434;"],
    ids=["none-declared", "other-loopback-port-declared", "remote-server-declared"],
)
def test_undeclared_loopback_port_is_refused(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    loopback_host: str,
    declared_spec: str | None,
) -> None:
    if declared_spec is not None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", declared_spec)
    req = _Request(host=loopback_host, port=UNDECLARED_LOOPBACK_PORT, path="/v1/chat/completions")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    payload = json.loads(flow.response.content)
    assert payload["error"]["type"] == "holon_forwarding_refused"


@pytest.mark.parametrize("loopback_host", LOOPBACK_HOSTS)
def test_declared_loopback_port_is_forwarded(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, loopback_host: str
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(host=loopback_host, port=DECLARED_LOOPBACK_PORT, path="/v1/chat/completions")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None
    assert (req.host, req.port, req.path) == (loopback_host, DECLARED_LOOPBACK_PORT, "/v1/chat/completions")


@pytest.mark.parametrize("path", ["/holon", "/holon/api/metrics", CAPABILITY_PATH])
def test_proxy_own_port_endpoints_still_served_without_local_declaration(addon: MitmproxyAddon, path: str) -> None:
    req = _Request(host="127.0.0.1", port=PROXY_PORT, path=path, method="GET")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200


@pytest.mark.parametrize("loopback_host", LOOPBACK_HOSTS)
@pytest.mark.parametrize("with_other_declared", [False, True], ids=["none-declared", "other-port-declared"])
def test_server_connect_blocks_undeclared_loopback_port_in_container(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    loopback_host: str,
    with_other_declared: bool,
) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "192.168.65.254")
    if with_other_declared:
        _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    data: Any = _ConnectData(loopback_host, UNDECLARED_LOOPBACK_PORT)
    addon.server_connect(data)
    assert data.server.address == (loopback_host, UNDECLARED_LOOPBACK_PORT)
    assert data.server.error is not None
    assert "undeclared loopback port" in data.server.error


def test_server_connect_rewrites_declared_loopback_port_in_container(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "192.168.65.254")
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    data: Any = _ConnectData("localhost", DECLARED_LOOPBACK_PORT)
    addon.server_connect(data)
    assert data.server.address == ("192.168.65.254", DECLARED_LOOPBACK_PORT)
    assert data.server.error is None


def test_cloud_target_with_proxy_host_header_is_never_routed_to_local_server(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host="api.anthropic.com",
        port=443,
        path="/v1/messages",
        method="POST",
        headers={"Host": f"127.0.0.1:{PROXY_PORT}", "x-api-key": "sk-ant-secret"},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None
    assert (req.host, req.port, req.scheme, req.path) == ("api.anthropic.com", 443, "https", "/v1/messages")
    assert req.headers["x-api-key"] == "sk-ant-secret"
    assert is_local_target(flow) is False
    assert getattr(flow, "holon_server_scope", "") == ""


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", f"//holon-local/127.0.0.1:{DECLARED_LOOPBACK_PORT}/v1/messages"),
        ("POST", f"/holon-local%2F127.0.0.1:{DECLARED_LOOPBACK_PORT}/v1/messages"),
        ("POST", "//holon-local/"),
        ("POST", "/holon-local%2F"),
        ("GET", "//holon/api/capability"),
        ("GET", "/%2fholon/api/capability"),
        ("POST", "//holon/api/capability"),
        ("POST", "/%2fholon/api/capability"),
    ],
)
@pytest.mark.parametrize("with_declared", [False, True], ids=["no-local", "with-local"])
def test_normalized_internal_paths_to_cloud_host_are_refused(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    with_declared: bool,
) -> None:
    if with_declared:
        _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host="api.anthropic.com",
        port=443,
        path=path,
        method=method,
        headers={"Host": "api.anthropic.com", "x-api-key": "sk-ant-secret"},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    assert json.loads(flow.response.content)["error"]["type"] == "holon_forwarding_refused"


@pytest.mark.parametrize("with_declared", [False, True], ids=["no-local", "with-local"])
def test_post_capability_with_cloud_target_and_proxy_host_header_is_refused(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, with_declared: bool
) -> None:
    if with_declared:
        _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host="api.anthropic.com",
        port=443,
        path=CAPABILITY_PATH,
        method="POST",
        headers={"Host": f"127.0.0.1:{PROXY_PORT}", "x-api-key": "sk-ant-secret"},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    assert json.loads(flow.response.content)["error"]["type"] == "holon_forwarding_refused"


@pytest.mark.parametrize(
    "path",
    [
        f"//holon-local/127.0.0.1:{DECLARED_LOOPBACK_PORT}/v1/messages",
        f"/holon-local%2F127.0.0.1:{DECLARED_LOOPBACK_PORT}/v1/messages",
    ],
)
def test_normalized_holon_local_path_to_proxy_routes_like_plain_path(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(host="127.0.0.1", port=PROXY_PORT, path=path, method="POST")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None
    assert (req.host, req.port, req.path) == ("127.0.0.1", DECLARED_LOOPBACK_PORT, "/v1/messages")


@pytest.mark.parametrize("path", ["//holon/api/capability", "/%2fholon/api/capability"])
def test_normalized_capability_path_to_proxy_serves_capability(addon: MitmproxyAddon, path: str) -> None:
    req = _Request(host="127.0.0.1", port=PROXY_PORT, path=path, method="GET")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 200
    assert "features" in json.loads(flow.response.content)


LOCAL_MACHINE_SPELLINGS = (
    "2130706433",
    "0x7f000001",
    "127.1",
    "0177.0.0.1",
    "0.0.0.0",
    "[::]",
    "::",
    "::ffff:127.0.0.1",
    "workstation.local",
    "workstation",
    "192.168.1.50",
)


@pytest.mark.parametrize("spelling", LOCAL_MACHINE_SPELLINGS)
def test_all_local_machine_spellings_refused_on_http_and_connect(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, spelling: str
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(host=spelling, port=UNDECLARED_LOOPBACK_PORT, path="/v1/chat/completions")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403

    connect_flow = SimpleNamespace(
        id="connect-1",
        request=_Request(host=spelling, port=UNDECLARED_LOOPBACK_PORT, path="", method="CONNECT"),
        response=None,
    )
    addon.http_connect(connect_flow)
    assert connect_flow.response is not None
    assert connect_flow.response.status_code == 403

    for container_mode in (False, True):
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda mode=container_mode: mode)
        data: Any = _ConnectData(spelling, UNDECLARED_LOOPBACK_PORT)
        addon.server_connect(data)
        assert data.server.error is not None
        assert "undeclared loopback port" in data.server.error


@pytest.mark.parametrize("resolved_ip", ["127.0.0.1", "::1", "0.0.0.0", "192.168.1.50"])
def test_hostname_resolving_to_local_address_blocked_on_undeclared_port(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, resolved_ip: str
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    calls: list[tuple[str, int]] = []

    def _resolve(host: str, port: int) -> tuple[str, ...]:
        calls.append((host, port))
        return (resolved_ip,)

    addon._resolve_host = _resolve
    data: Any = _ConnectData("local-alias.example", UNDECLARED_LOOPBACK_PORT)
    addon.server_connect(data)
    assert calls == [("local-alias.example", UNDECLARED_LOOPBACK_PORT)]
    assert data.server.error is not None
    assert "undeclared loopback port" in data.server.error


def test_portless_declaration_allows_default_port_80_and_refuses_other_ports(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost")
    ok_req = _Request(host="127.0.0.1", port=80, path="/v1/chat/completions")
    outcome_ok, flow_ok = _run_prelude(addon, ok_req)
    assert outcome_ok is Outcome.CONTINUE
    assert flow_ok.response is None

    bad_req = _Request(host="127.0.0.1", port=UNDECLARED_LOOPBACK_PORT, path="/v1/chat/completions")
    outcome_bad, flow_bad = _run_prelude(addon, bad_req)
    assert outcome_bad is Outcome.HALT
    assert flow_bad.response is not None
    assert flow_bad.response.status_code == 403


def test_single_resolution_pins_ip_and_prevents_dns_rebinding(addon: MitmproxyAddon) -> None:
    answers = iter([("93.184.216.34",), ("127.0.0.1",)])
    calls: list[tuple[str, int]] = []

    def _rebinding_resolve(host: str, port: int) -> tuple[str, ...]:
        calls.append((host, port))
        return next(answers)

    addon._resolve_host = _rebinding_resolve
    data: Any = _ConnectData("rebind.example", 443)
    addon.server_connect(data)
    assert calls == [("rebind.example", 443)]
    assert data.server.error is None
    assert data.server.address == ("93.184.216.34", 443)
    assert data.server.sni == "rebind.example"


def test_cloud_request_performs_zero_dns_in_request_and_one_in_server_connect(addon: MitmproxyAddon) -> None:
    calls: list[tuple[str, int]] = []

    def _resolve(host: str, port: int) -> tuple[str, ...]:
        calls.append((host, port))
        return ("160.79.104.10",)

    addon._resolve_host = _resolve
    req = _Request(host="api.anthropic.com", port=443, path="/v1/messages", method="POST")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None
    assert calls == []

    data: Any = _ConnectData("api.anthropic.com", 443)
    addon.server_connect(data)
    assert calls == [("api.anthropic.com", 443)]
    assert data.server.error is None
    assert data.server.address == ("160.79.104.10", 443)
    assert data.server.sni == "api.anthropic.com"


def test_unresolvable_hostname_fails_closed(addon: MitmproxyAddon) -> None:
    def _fail(_host: str, _port: int) -> tuple[str, ...]:
        raise OSError("nxdomain")

    addon._resolve_host = _fail
    data: Any = _ConnectData("nonexistent.invalid", 443)
    addon.server_connect(data)
    assert data.server.error is not None
    assert "unresolvable host" in data.server.error


@pytest.mark.parametrize(
    "host_header",
    [
        f"0.0.0.0:{UNDECLARED_LOOPBACK_PORT}",
        f"[::]:{UNDECLARED_LOOPBACK_PORT}",
    ],
)
def test_unspecified_host_header_with_port_is_refused(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, host_header: str
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(
        host="api.openai.com",
        port=443,
        path="/v1/chat/completions",
        headers={"Host": host_header},
    )
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.HALT
    assert flow.response is not None
    assert flow.response.status_code == 403
    assert json.loads(flow.response.content)["error"]["type"] == "holon_forwarding_refused"


def test_container_mode_pins_resolved_local_ip_and_rewrites_to_gateway(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "192.168.65.254")
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    calls: list[tuple[str, int]] = []

    def _resolve(host: str, port: int) -> tuple[str, ...]:
        calls.append((host, port))
        return ("127.0.0.1",)

    addon._resolve_host = _resolve
    data: Any = _ConnectData("local-alias.example", DECLARED_LOOPBACK_PORT)
    addon.server_connect(data)
    assert calls == [("local-alias.example", DECLARED_LOOPBACK_PORT)]
    assert data.server.error is None
    assert data.server.address == ("192.168.65.254", DECLARED_LOOPBACK_PORT)


def test_container_mode_allows_declared_host_hostname_without_dns_lookup(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "192.168.65.254")
    monkeypatch.setenv(
        "HOLON_HOST_LOCAL_HOSTS",
        f"devbox:{DECLARED_LOOPBACK_PORT},host.docker.internal:{DECLARED_LOOPBACK_PORT};",
    )

    def _fail(_host: str, _port: int) -> tuple[str, ...]:
        raise OSError("nxdomain")

    addon._resolve_host = _fail
    data: Any = _ConnectData("devbox", DECLARED_LOOPBACK_PORT)
    addon.server_connect(data)
    assert data.server.error is None
    assert data.server.address == ("192.168.65.254", DECLARED_LOOPBACK_PORT)


def test_portless_host_header_inherits_https_default_port(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_loopback(monkeypatch, 443)
    req = _Request(host="localhost", port=443, path="/v1/chat/completions", headers={"Host": "localhost"})
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None

    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    refused_req = _Request(host="localhost", port=443, path="/v1/chat/completions", headers={"Host": "localhost"})
    outcome_bad, flow_bad = _run_prelude(addon, refused_req)
    assert outcome_bad is Outcome.HALT
    assert flow_bad.response is not None
    assert flow_bad.response.status_code == 403
