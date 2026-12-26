from __future__ import annotations

import asyncio
import contextlib
import datetime
import importlib
import json
import socket
import ssl
from collections.abc import AsyncGenerator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from mitmproxy import ctx as mitm_ctx
from mitmproxy.options import Options
from mitmproxy.tools.dump import DumpMaster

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
    monkeypatch.setattr(importlib.import_module("holon_coherence.proxy.addon"), "in_container", lambda: False)
    for mod in (
        "holon_coherence.proxy.addon",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.steps.apply_cache",
        "holon_coherence.proxy.steps.record_metrics",
    ):
        monkeypatch.setattr(importlib.import_module(mod), "log_telemetry", lambda _msg: None)
    proxy = MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))
    monkeypatch.setattr(proxy, "_proxy_own_ports", lambda: (PROXY_PORT,))
    proxy._host_name_fn = lambda: "devbox.local"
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
    ("target", "port", "host_header", "expected_local"),
    [
        ("203.0.113.10", 443, "api.anthropic.com", False),
        ("api.anthropic.com", 443, "api.anthropic.com", False),
        ("api.anthropic.com", 443, f"127.0.0.1:{PROXY_PORT}", False),
        ("api.anthropic.com", 443, "localhost", False),
        ("api.anthropic.com", 443, "host.docker.internal", False),
        ("203.0.113.10", 443, "llm.internal.example", True),
        ("127.0.0.1", DECLARED_LOOPBACK_PORT, f"127.0.0.1:{DECLARED_LOOPBACK_PORT}", True),
        ("127.0.0.1", DECLARED_LOOPBACK_PORT, "api.anthropic.com", True),
    ],
)
def test_host_header_decides_unless_only_it_names_this_machine(
    monkeypatch: pytest.MonkeyPatch, target: str, port: int, host_header: str, expected_local: bool
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    req = _Request(host=target, port=port, path="/v1/messages", headers={"Host": host_header})
    assert is_local_target(SimpleNamespace(request=req, provider="anthropic")) is expected_local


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
    "localhost",
    "devbox.local",
    "devbox",
    "host.docker.internal",
    "gateway.docker.internal",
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


@pytest.mark.parametrize(
    ("host", "port"),
    [
        ("192.168.1.50", UNDECLARED_LOOPBACK_PORT),
        ("custom.local.example", UNDECLARED_LOOPBACK_PORT),
        ("api.anthropic.com", 443),
    ],
)
def test_non_local_interface_and_custom_names_forwarded_without_lookup(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, host: str, port: int
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    getaddrinfo_calls: list[tuple[Any, ...]] = []
    detect_calls: list[int] = []

    def _forbid_getaddrinfo(*args: Any, **kwargs: Any) -> Any:
        getaddrinfo_calls.append(args)
        raise AssertionError("proxy must not call socket.getaddrinfo")

    def _forbid_detect() -> tuple[str, ...]:
        detect_calls.append(1)
        raise AssertionError("proxy must not call detect_host_addresses")

    monkeypatch.setattr("socket.getaddrinfo", _forbid_getaddrinfo)
    monkeypatch.setattr("holon_coherence.host_local.detect_host_addresses", _forbid_detect)

    req = _Request(host=host, port=port, path="/v1/messages")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None

    connect_flow = SimpleNamespace(
        id="connect-nonlocal",
        request=_Request(host=host, port=port, path="", method="CONNECT"),
        response=None,
    )
    addon.http_connect(connect_flow)
    assert connect_flow.response is None

    data: Any = _ConnectData(host, port)
    addon.server_connect(data)
    assert data.server.address == (host, port)
    assert data.server.error is None
    assert data.server.sni is None
    assert getaddrinfo_calls == []
    assert detect_calls == []


@pytest.mark.parametrize(
    ("host", "expected_container_host"),
    [
        ("localhost", "192.168.65.254"),
        ("127.0.0.1", "192.168.65.254"),
        ("host.docker.internal", "host.docker.internal"),
        ("gateway.docker.internal", "gateway.docker.internal"),
    ],
)
def test_declared_local_server_reachable_on_host_and_in_container(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    expected_container_host: str,
) -> None:
    _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "192.168.65.254")

    req = _Request(host=host, port=DECLARED_LOOPBACK_PORT, path="/v1/chat/completions")
    outcome, flow = _run_prelude(addon, req)
    assert outcome is Outcome.CONTINUE
    assert flow.response is None

    connect_flow = SimpleNamespace(
        id="connect-declared",
        request=_Request(host=host, port=DECLARED_LOOPBACK_PORT, path="", method="CONNECT"),
        response=None,
    )
    addon.http_connect(connect_flow)
    assert connect_flow.response is None

    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: False)
    host_data: Any = _ConnectData(host, DECLARED_LOOPBACK_PORT)
    addon.server_connect(host_data)
    assert host_data.server.error is None
    assert host_data.server.address == (host, DECLARED_LOOPBACK_PORT)

    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    container_data: Any = _ConnectData(host, DECLARED_LOOPBACK_PORT)
    addon.server_connect(container_data)
    assert container_data.server.error is None
    assert container_data.server.address == (expected_container_host, DECLARED_LOOPBACK_PORT)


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


def _build_tls_context(tmp_path: Path, dns_names: tuple[str, ...]) -> ssl.SSLContext:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns_names[0])])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name) for name in dns_names]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "upstream-cert.pem"
    key_path = tmp_path / "upstream-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls_ctx.load_cert_chain(str(cert_path), str(key_path))
    return tls_ctx


class _FakeTlsUpstream:
    def __init__(self, tls_ctx: ssl.SSLContext | None) -> None:
        self._tls_ctx = tls_ctx
        self.connections = 0
        self.requests: list[dict[str, Any]] = []
        self._server: asyncio.AbstractServer | None = None
        self.port = 0

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0, ssl=self._tls_ctx)
        self.port = int(self._server.sockets[0].getsockname()[1])

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                lines = head.decode("iso-8859-1").split("\r\n")
                method, path, _ = lines[0].split(" ", 2)
                headers: dict[str, str] = {}
                for line in lines[1:]:
                    if ":" in line:
                        key, val = line.split(":", 1)
                        headers[key.strip().lower()] = val.strip()
                length = int(headers.get("content-length", "0"))
                body = await reader.readexactly(length) if length else b""
                self.requests.append({"method": method, "path": path, "headers": headers, "body": body})
                resp_body = json.dumps({"ok": True, "path": path}).encode("utf-8")
                conn_hdr = "close" if headers.get("connection", "").lower() == "close" else "keep-alive"
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(resp_body)}\r\nConnection: {conn_hdr}\r\n\r\n".encode("ascii")
                    + resp_body
                )
                await writer.drain()
                if conn_hdr == "close":
                    break
        except (asyncio.IncompleteReadError, ConnectionError, ssl.SSLError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


def _install_injected_dns(
    monkeypatch: pytest.MonkeyPatch,
    records: dict[str, list[tuple[str, int]]],
) -> dict[str, int]:
    counts: dict[str, int] = {}

    def _resolve_entries(host: Any, port: Any) -> list[tuple[Any, ...]]:
        host_str = host.decode("ascii") if isinstance(host, bytes) else str(host)
        if host_str in ("127.0.0.1", "::1", "localhost"):
            port_num = int(port or 0)
            family = socket.AF_INET6 if host_str == "::1" else socket.AF_INET
            addr = (host_str, port_num, 0, 0) if family == socket.AF_INET6 else (host_str, port_num)
            return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", addr)]
        if host_str not in records:
            raise AssertionError(f"unexpected DNS lookup for {host_str!r}")
        counts[host_str] = counts.get(host_str, 0) + 1
        return [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, dst_port))
            for ip, dst_port in records[host_str]
        ]

    async def _fake_loop_getaddrinfo(
        self: asyncio.AbstractEventLoop,
        host: Any,
        port: Any,
        *_args: Any,
        **_kwargs: Any,
    ) -> list[tuple[Any, ...]]:
        return _resolve_entries(host, port)

    def _fake_socket_getaddrinfo(host: Any, port: Any, *_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        return _resolve_entries(host, port)

    monkeypatch.setattr(asyncio.AbstractEventLoop, "getaddrinfo", _fake_loop_getaddrinfo)
    monkeypatch.setattr(socket, "getaddrinfo", _fake_socket_getaddrinfo)
    return counts


@contextlib.asynccontextmanager
async def _running_real_proxy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_addon: bool,
    tag: str,
) -> AsyncGenerator[tuple[int, MitmproxyAddon | None]]:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ENABLE_WIRE_LOGGING", raising=False)
    monkeypatch.delenv("HOLON_PASSIVE_MONITORING", raising=False)
    monkeypatch.setattr(importlib.import_module("holon_coherence.proxy.addon"), "in_container", lambda: False)
    monkeypatch.setattr(
        importlib.import_module("holon_coherence.proxy.steps.route_local_target"), "in_container", lambda: False
    )
    confdir = tmp_path / f"mitm-{tag}"
    confdir.mkdir(parents=True, exist_ok=True)
    saved_ctx = [
        (attr, hasattr(mitm_ctx, attr), getattr(mitm_ctx, attr, None)) for attr in ("master", "options", "log")
    ]
    master = DumpMaster(
        Options(listen_host="127.0.0.1", listen_port=0, ssl_insecure=True, confdir=str(confdir)),
        with_termlog=False,
        with_dumper=False,
    )
    addon_obj: MitmproxyAddon | None = None
    if with_addon:
        addon_obj = MitmproxyAddon(cache_dir=str(tmp_path / f"cache-{tag}"), wire_log_dir=str(tmp_path / f"wire-{tag}"))
        addon_obj._host_name_fn = lambda: "devbox.local"
        master.addons.add(addon_obj)
    run_task = asyncio.create_task(master.run())
    try:
        proxy_port = 0
        for _ in range(200):
            proxy_addon = master.addons.get("proxyserver")
            addrs = proxy_addon.listen_addrs() if proxy_addon is not None else ()
            if addrs:
                proxy_port = int(addrs[0][1])
                break
            await asyncio.sleep(0.01)
        assert proxy_port > 0
        monkeypatch.setenv("HOLON_PROXY_PORT", str(proxy_port))
        yield proxy_port, addon_obj
    finally:
        master.shutdown()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.wait_for(run_task, timeout=5.0)
        # why: DumpMaster sets global mitmproxy.ctx attributes and does not restore them on shutdown
        for attr, existed, value in saved_ctx:
            if existed:
                setattr(mitm_ctx, attr, value)
            elif hasattr(mitm_ctx, attr):
                delattr(mitm_ctx, attr)


async def _read_http_response(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    head = await reader.readuntil(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    length = 0
    for line in lines[1:]:
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1].strip())
    body = await reader.readexactly(length) if length else b""
    return status, body


async def _connect_and_post_https(
    proxy_port: int,
    target_host: str,
    target_port: int,
    requests_spec: list[tuple[str, bytes]],
) -> tuple[int, list[tuple[int, bytes]]]:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
    try:
        writer.write(
            f"CONNECT {target_host}:{target_port} HTTP/1.1\r\nHost: {target_host}:{target_port}\r\n\r\n".encode("ascii")
        )
        await writer.drain()
        connect_status, connect_body = await _read_http_response(reader)
        if connect_status != 200:
            return connect_status, [(connect_status, connect_body)]
        tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls_ctx.check_hostname = False
        tls_ctx.verify_mode = ssl.CERT_NONE
        await writer.start_tls(tls_ctx, server_hostname=target_host)
        responses: list[tuple[int, bytes]] = []
        for idx, (path, body) in enumerate(requests_spec):
            conn_hdr = "close" if idx == len(requests_spec) - 1 else "keep-alive"
            writer.write(
                f"POST {path} HTTP/1.1\r\nHost: {target_host}:{target_port}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                f"Connection: {conn_hdr}\r\n\r\n".encode("ascii")
                + body
            )
            await writer.drain()
            responses.append(await _read_http_response(reader))
        return connect_status, responses
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


def _reserve_closed_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_real_proxy_connect_cloud_anthropic_thinking_and_cache_control_matches_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        tls_ctx = _build_tls_context(tmp_path, ("api.anthropic.com",))
        payload = json.dumps(
            {
                "model": "claude-sonnet-4-5",
                "max_tokens": 1024,
                "thinking": {"type": "enabled", "budget_tokens": 512},
                "system": [{"type": "text", "text": "Be concise.", "cache_control": {"type": "ephemeral"}}],
                "messages": [{"role": "user", "content": "Hello cloud"}],
            }
        ).encode("utf-8")

        results: dict[str, dict[str, Any]] = {}
        for label, with_addon in (("baseline", False), ("addon", True)):
            upstream = _FakeTlsUpstream(tls_ctx)
            await upstream.start()
            try:
                _install_injected_dns(monkeypatch, {"api.anthropic.com": [("127.0.0.1", upstream.port)]})
                _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
                async with _running_real_proxy(tmp_path, monkeypatch, with_addon=with_addon, tag=label) as (
                    proxy_port,
                    _addon,
                ):
                    connect_status, responses = await _connect_and_post_https(
                        proxy_port, "api.anthropic.com", upstream.port, [("/v1/messages", payload)]
                    )
                    assert connect_status == 200
                    assert responses[0][0] == 200
                assert len(upstream.requests) == 1
                results[label] = upstream.requests[0]
            finally:
                await upstream.close()

        assert results["addon"]["path"] == results["baseline"]["path"] == "/v1/messages"
        assert results["addon"]["headers"]["host"].split(":", 1)[0] == "api.anthropic.com"
        assert json.loads(results["addon"]["body"]) == json.loads(results["baseline"]["body"])
        assert json.loads(results["addon"]["body"])["thinking"] == {"type": "enabled", "budget_tokens": 512}
        assert json.loads(results["addon"]["body"])["system"][0]["cache_control"] == {"type": "ephemeral"}

    asyncio.run(_run())


def test_real_proxy_connect_gemini_keeps_host_path_and_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run() -> None:
        host = "generativelanguage.googleapis.com"
        path = "/v1beta/models/gemini-2.5-pro:generateContent"
        tls_ctx = _build_tls_context(tmp_path, (host,))
        payload = json.dumps({"contents": [{"role": "user", "parts": [{"text": "Ping Gemini"}]}]}).encode("utf-8")

        results: dict[str, dict[str, Any]] = {}
        for label, with_addon in (("baseline", False), ("addon", True)):
            upstream = _FakeTlsUpstream(tls_ctx)
            await upstream.start()
            try:
                _install_injected_dns(monkeypatch, {host: [("127.0.0.1", upstream.port)]})
                _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
                async with _running_real_proxy(tmp_path, monkeypatch, with_addon=with_addon, tag=label) as (
                    proxy_port,
                    _addon,
                ):
                    connect_status, responses = await _connect_and_post_https(
                        proxy_port, host, upstream.port, [(path, payload)]
                    )
                    assert connect_status == 200
                    assert responses[0][0] == 200
                assert len(upstream.requests) == 1
                results[label] = upstream.requests[0]
            finally:
                await upstream.close()

        assert results["addon"]["path"] == results["baseline"]["path"] == path
        assert results["addon"]["headers"]["host"].split(":", 1)[0] == host
        assert json.loads(results["addon"]["body"]) == json.loads(results["baseline"]["body"])

    asyncio.run(_run())


def test_real_proxy_connect_dead_first_address_falls_back_to_second_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        host = "cloud-failover.example"
        tls_ctx = _build_tls_context(tmp_path, (host,))
        upstream = _FakeTlsUpstream(tls_ctx)
        await upstream.start()
        try:
            dead_port = _reserve_closed_loopback_port()
            _install_injected_dns(
                monkeypatch,
                {host: [("127.0.0.1", dead_port), ("127.0.0.1", upstream.port)]},
            )
            _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
            async with _running_real_proxy(tmp_path, monkeypatch, with_addon=True, tag="failover") as (
                proxy_port,
                _addon,
            ):
                connect_status, responses = await _connect_and_post_https(
                    proxy_port, host, upstream.port, [("/v1/messages", b'{"model":"m","messages":[]}')]
                )
                assert connect_status == 200
                assert responses[0][0] == 200
            assert upstream.connections == 1
            assert len(upstream.requests) == 1
        finally:
            await upstream.close()

    asyncio.run(_run())


def test_real_proxy_connect_three_requests_match_main_lookup_and_connection_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        host = "api.anthropic.com"
        tls_ctx = _build_tls_context(tmp_path, (host,))
        requests_spec = [
            (
                "/v1/messages",
                json.dumps({"model": "claude-sonnet-4-5", "messages": [{"role": "user", "content": f"q-{i}"}]}).encode(
                    "utf-8"
                ),
            )
            for i in range(3)
        ]

        counts: dict[str, tuple[int, int]] = {}
        for label, with_addon in (("baseline", False), ("addon", True)):
            upstream = _FakeTlsUpstream(tls_ctx)
            await upstream.start()
            try:
                dns_counts = _install_injected_dns(monkeypatch, {host: [("127.0.0.1", upstream.port)]})
                _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
                async with _running_real_proxy(tmp_path, monkeypatch, with_addon=with_addon, tag=label) as (
                    proxy_port,
                    _addon,
                ):
                    connect_status, responses = await _connect_and_post_https(
                        proxy_port, host, upstream.port, requests_spec
                    )
                    assert connect_status == 200
                    assert [status for status, _ in responses] == [200, 200, 200]
                assert len(upstream.requests) == 3
                counts[label] = (dns_counts.get(host, 0), upstream.connections)
            finally:
                await upstream.close()

        assert counts["addon"] == counts["baseline"]
        assert counts["addon"][0] >= 1
        assert counts["addon"][1] == 1

    asyncio.run(_run())


def test_real_proxy_connect_undeclared_literal_local_spelling_sends_nothing_to_listener(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        accepted = 0

        async def _on_accept(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal accepted
            accepted += 1
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

        listener = await asyncio.start_server(_on_accept, "127.0.0.1", 0)
        undeclared_port = int(listener.sockets[0].getsockname()[1])
        try:
            _install_injected_dns(monkeypatch, {})
            _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
            async with _running_real_proxy(tmp_path, monkeypatch, with_addon=True, tag="refuse") as (
                proxy_port,
                _addon,
            ):
                for spelling in ("127.1", "2130706433", "host.docker.internal", "gateway.docker.internal"):
                    connect_status, _ = await _connect_and_post_https(proxy_port, spelling, undeclared_port, [])
                    assert connect_status == 403
            assert accepted == 0
        finally:
            listener.close()
            await listener.wait_closed()

    asyncio.run(_run())


CLOUD_ADDRESS = "203.0.113.10"
CLOUD_ADDRESS_CASES: dict[str, tuple[str, str, dict[str, Any]]] = {
    "claude": (
        "api.anthropic.com",
        "/v1/messages",
        {
            "model": "claude-sonnet-4-5",
            "max_tokens": 1024,
            "thinking": {"type": "enabled", "budget_tokens": 512},
            "system": [{"type": "text", "text": "Be concise.", "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": "Hello cloud"}],
        },
    ),
    "gemini": (
        "generativelanguage.googleapis.com",
        "/v1beta/models/gemini-2.5-pro:generateContent",
        {"contents": [{"role": "user", "parts": [{"text": "Ping Gemini"}]}]},
    ),
}


def _lead_cloud_address_to_upstream(monkeypatch: pytest.MonkeyPatch, cloud_port: int, upstream_port: int) -> list[Any]:
    dialled: list[Any] = []
    real_open_connection = asyncio.open_connection

    async def _open_connection(host: Any = None, port: Any = None, **kwargs: Any) -> Any:
        if host == "127.0.0.1":
            return await real_open_connection(host, port, **kwargs)
        dialled.append((host, port))
        assert (host, port) == (CLOUD_ADDRESS, cloud_port)
        return await real_open_connection("127.0.0.1", upstream_port, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", _open_connection)
    return dialled


async def _post_to_cloud_address(proxy_port: int, transport: str, cloud_host: str, path: str, body: bytes) -> int:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
    try:
        request_target = path
        if transport == "connect":
            writer.write(f"CONNECT {CLOUD_ADDRESS}:443 HTTP/1.1\r\nHost: {CLOUD_ADDRESS}:443\r\n\r\n".encode("ascii"))
            await writer.drain()
            connect_status, _ = await _read_http_response(reader)
            assert connect_status == 200
            tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls_ctx.check_hostname = False
            tls_ctx.verify_mode = ssl.CERT_NONE
            await writer.start_tls(tls_ctx, server_hostname=cloud_host)
        else:
            request_target = f"http://{CLOUD_ADDRESS}{path}"
        writer.write(
            f"POST {request_target} HTTP/1.1\r\nHost: {cloud_host}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n".encode("ascii")
            + body
        )
        await writer.drain()
        status, _ = await _read_http_response(reader)
        return status
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


@pytest.mark.parametrize("provider", sorted(CLOUD_ADDRESS_CASES))
@pytest.mark.parametrize("transport", ["connect", "plain"])
def test_real_proxy_cloud_address_target_named_by_host_header_matches_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transport: str, provider: str
) -> None:
    cloud_host, path, payload = CLOUD_ADDRESS_CASES[provider]
    body = json.dumps(payload).encode("utf-8")
    cloud_port = 443 if transport == "connect" else 80

    async def _run() -> None:
        tls_ctx = _build_tls_context(tmp_path, (cloud_host,)) if transport == "connect" else None
        results: dict[str, dict[str, Any]] = {}
        for label, with_addon in (("baseline", False), ("addon", True)):
            upstream = _FakeTlsUpstream(tls_ctx)
            await upstream.start()
            try:
                _install_injected_dns(monkeypatch, {})
                _declare_loopback(monkeypatch, DECLARED_LOOPBACK_PORT)
                with monkeypatch.context() as redirect:
                    dialled = _lead_cloud_address_to_upstream(redirect, cloud_port, upstream.port)
                    async with _running_real_proxy(tmp_path, monkeypatch, with_addon=with_addon, tag=label) as (
                        proxy_port,
                        _addon,
                    ):
                        assert await _post_to_cloud_address(proxy_port, transport, cloud_host, path, body) == 200
                assert dialled == [(CLOUD_ADDRESS, cloud_port)]
                assert len(upstream.requests) == 1
                results[label] = upstream.requests[0]
            finally:
                await upstream.close()

        assert results["addon"]["path"] == results["baseline"]["path"] == path
        assert results["addon"]["headers"]["host"] == results["baseline"]["headers"]["host"] == cloud_host
        assert json.loads(results["addon"]["body"]) == json.loads(results["baseline"]["body"]) == payload

    asyncio.run(_run())
