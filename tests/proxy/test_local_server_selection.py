from __future__ import annotations

import importlib
import itertools
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from holon_coherence.commands.start import plan_local_llm_route
from holon_coherence.host_local import (
    GATEWAY_HOSTNAME,
    LocalTarget,
    decode_declared_servers,
    encode_declared_servers,
    expand_equivalence_class,
)
from holon_coherence.local_server_groups import (
    LOCAL_SERVER_PATH_PREFIX,
    declare_servers_of_this_machine,
    join_declared_specs,
    server_name_prefix,
    targets_on_this_machine,
)
from holon_coherence.proxy.addon import MitmproxyAddon
from holon_coherence.proxy.local_server_selection import (
    ServerName,
    choose_local_server,
    read_server_name,
)
from holon_coherence.proxy.steps import REQUEST_PRELUDE
from holon_coherence.proxy.steps.base import Outcome, ProxyAddon, RequestContext, run_steps
from holon_coherence.proxy.steps.route_local_target import route_local_target

ROUTE_MODULE = "holon_coherence.proxy.steps.route_local_target"
PROXY_PORT = 8080
CHAT_PATH = "/v1/chat/completions"
PORTLESS_REFUSAL = (
    "local server {host} was declared without a port, and its requests would reach this proxy again; "
    "declare it with a port, for example --local-llm-base {host}:11434"
)
OPENAI_BODY = json.dumps({"model": "m", "messages": [{"role": "user", "content": "project secret"}]})
HOST_ADDRESS = "192.168.1.5"

OLLAMA = LocalTarget("localhost", 11434)
LLAMA = LocalTarget("127.0.0.1", 8081)
LAN = LocalTarget("10.0.0.7", 8080)


class _StubRequest:
    def __init__(self, path: str, host: str = "127.0.0.1", port: int = PROXY_PORT, text: str = OPENAI_BODY) -> None:
        self.host = host
        self.port = port
        self.scheme = "http"
        self.path = path
        self.method = "POST"
        self.headers: dict[str, str] = {"Content-Type": "application/json"}
        self.text = text

    @property
    def pretty_host(self) -> str:
        return self.host

    @property
    def pretty_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}{self.path}"

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


class _StubAddon:
    def _proxy_own_ports(self) -> tuple[int, ...]:
        return (PROXY_PORT,)


def _flow(request: _StubRequest) -> SimpleNamespace:
    return SimpleNamespace(id="flow-1", request=request, response=None)


def _route(path: str, host: str = "127.0.0.1") -> tuple[Outcome, RequestContext]:
    ctx = RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), _flow(_StubRequest(path, host=host)))
    return route_local_target(ctx), ctx


def _declaration(target: LocalTarget) -> tuple[LocalTarget, ...]:
    spellings = expand_equivalence_class(target, (HOST_ADDRESS,))
    return (target, *(spelling for spelling in spellings if spelling != target))


def _declare(monkeypatch: pytest.MonkeyPatch, *targets: LocalTarget) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers(tuple(map(_declaration, targets))))


def _named(target: LocalTarget, api_path: str = CHAT_PATH) -> str:
    return f"{LOCAL_SERVER_PATH_PREFIX}{target.canonical}{api_path}"


def _dialled(ctx: RequestContext) -> tuple[str, int, str]:
    request = ctx.flow.request
    return request.host, request.port, request.scheme


def _assert_refused(outcome: Outcome, ctx: RequestContext, status: int) -> str:
    assert outcome is Outcome.HALT
    assert ctx.flow.response.status_code == status
    assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")
    message = json.loads(ctx.flow.response.content)["error"]["message"]
    assert LOCAL_SERVER_PATH_PREFIX in message
    return message


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    for var in (
        "HOLON_HOST_LOCAL_HOSTS",
        "HOLON_PROXY_PORT",
        "HOLON_PASSIVE_MONITORING",
        "HOLON_WIRE_LOG_BASE_DIR",
        "HOLON_AGY_MODEL",
        "HOLON_LOCAL_MODEL",
        "HOLON_COHERENCE_API_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: False)


@pytest.mark.parametrize("declared", [(OLLAMA, LLAMA), (LLAMA, OLLAMA)])
@pytest.mark.parametrize("named", [OLLAMA, LLAMA])
def test_named_server_is_reached_in_either_declared_order(
    monkeypatch: pytest.MonkeyPatch, declared: tuple[LocalTarget, ...], named: LocalTarget
) -> None:
    _declare(monkeypatch, *declared)
    outcome, ctx = _route(_named(named, "/v1/chat/completions?stream=1"))
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert _dialled(ctx) == (named.host, named.port, "http")
    assert ctx.flow.request.path == "/v1/chat/completions?stream=1"
    assert ctx.path_clean == CHAT_PATH
    assert ctx.url == f"http://{named.host}:{named.port}/v1/chat/completions?stream=1"


@pytest.mark.parametrize("declared", [OLLAMA, LocalTarget("::1", 11434)])
def test_unnamed_request_with_one_server_goes_to_the_declared_spelling(
    monkeypatch: pytest.MonkeyPatch, declared: LocalTarget
) -> None:
    _declare(monkeypatch, declared)
    outcome, ctx = _route(CHAT_PATH)
    assert outcome is Outcome.CONTINUE
    assert _dialled(ctx) == (declared.host, 11434, "http")
    assert ctx.flow.request.path == CHAT_PATH


@pytest.mark.parametrize("spelling", ["localhost", "127.0.0.1", "::1", HOST_ADDRESS])
@pytest.mark.parametrize("in_container", [False, True])
def test_every_spelling_of_one_server_names_that_server(
    monkeypatch: pytest.MonkeyPatch, spelling: str, in_container: bool
) -> None:
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: in_container)
    _declare(monkeypatch, OLLAMA)
    outcome, ctx = _route(_named(LocalTarget(spelling, 11434)))
    assert outcome is Outcome.CONTINUE
    assert _dialled(ctx) == (GATEWAY_HOSTNAME if in_container else spelling, 11434, "http")
    assert ctx.flow.request.path == CHAT_PATH


def test_unnamed_request_in_container_dials_the_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: True)
    _declare(monkeypatch, OLLAMA)
    outcome, ctx = _route(CHAT_PATH)
    assert outcome is Outcome.CONTINUE
    assert _dialled(ctx) == (GATEWAY_HOSTNAME, 11434, "http")


@pytest.mark.parametrize(
    "declared",
    [(OLLAMA, LLAMA), (LLAMA, OLLAMA), (LocalTarget("localhost", 8080), LAN), (LAN, LocalTarget("localhost", 8080))],
    ids=["ports-a-b", "ports-b-a", "same-port-a-b", "same-port-b-a"],
)
def test_unnamed_request_with_two_servers_is_refused(
    monkeypatch: pytest.MonkeyPatch, declared: tuple[LocalTarget, ...]
) -> None:
    _declare(monkeypatch, *declared)
    outcome, ctx = _route(CHAT_PATH)
    message = _assert_refused(outcome, ctx, 421)
    assert all(f"[{target.canonical}]" in message for target in declared)
    assert "2 local servers are declared and the request names none" in message
    assert "a session started by holon-coherence names its own server" in message
    assert "until the proxy is stopped with `holon-coherence stop`" in message
    assert ctx.flow.request.path == CHAT_PATH


def test_unnamed_request_with_two_legacy_same_port_servers_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:8080,10.0.0.7:8080")
    _assert_refused(*_route(CHAT_PATH), 421)


@pytest.mark.parametrize("named", [LocalTarget("localhost", 9999), LocalTarget("10.0.0.8", 11434), LAN])
def test_named_server_that_is_not_declared_is_refused(monkeypatch: pytest.MonkeyPatch, named: LocalTarget) -> None:
    _declare(monkeypatch, OLLAMA)
    message = _assert_refused(*_route(_named(named)), 421)
    assert "[localhost:11434]" in message
    assert named.canonical in message


def test_named_request_with_no_server_declared_is_refused() -> None:
    message = _assert_refused(*_route(_named(OLLAMA)), 421)
    assert "declared local servers: none" in message


@pytest.mark.parametrize(
    "path",
    [
        "/holon-local/",
        "/holon-local//v1/chat/completions",
        "/holon-local/localhost/v1/chat/completions",
        "/holon-local/localhost:/v1/chat/completions",
        "/holon-local/localhost:0/v1/chat/completions",
        "/holon-local/localhost:99999/v1/chat/completions",
        "/holon-local/:::1:80/v1/chat/completions",
        "/holon-local/a%2fb:80/v1/chat/completions",
        "/holon-local/localhost%3a11434/v1/chat/completions",
        "/holon-local/user@localhost:11434/v1/chat/completions",
        "/holon-local/0.0.0.0:80/v1/chat/completions",
        "/holon-local/[::]:80/v1/chat/completions",
        "/holon-local/http:%2f%2flocalhost:11434/v1",
    ],
)
@pytest.mark.parametrize("declared", [(), (OLLAMA,)])
def test_unreadable_server_name_is_refused(
    monkeypatch: pytest.MonkeyPatch, path: str, declared: tuple[LocalTarget, ...]
) -> None:
    _declare(monkeypatch, *declared)
    _assert_refused(*_route(path), 400)


@pytest.mark.parametrize("host", ["api.anthropic.com", "10.0.0.7", "localhost.example"])
def test_ordinary_request_to_another_host_is_unchanged(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    _declare(monkeypatch, OLLAMA, LLAMA)
    outcome, ctx = _route(CHAT_PATH, host=host)
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert _dialled(ctx) == (host, PROXY_PORT, "http")
    assert ctx.flow.request.path == CHAT_PATH


@pytest.mark.parametrize("host", ["api.anthropic.com", "10.0.0.7", "localhost.example"])
def test_internal_path_to_another_host_is_refused(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    _declare(monkeypatch, OLLAMA, LLAMA)
    path = _named(OLLAMA)
    outcome, ctx = _route(path, host=host)
    assert outcome is Outcome.HALT
    assert ctx.flow.response is not None
    assert ctx.flow.response.status_code == 403
    assert _dialled(ctx) == (host, PROXY_PORT, "http")
    assert ctx.flow.request.path == path


@pytest.mark.parametrize("path", [CHAT_PATH, "/holon-local-other/v1"])
def test_unnamed_request_with_no_server_declared_is_unchanged(path: str) -> None:
    outcome, ctx = _route(path)
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")
    assert ctx.flow.request.path == path


@pytest.fixture
def addon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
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


def _prelude(addon: MitmproxyAddon, request: _StubRequest) -> tuple[Outcome, RequestContext]:
    ctx = RequestContext.from_flow(addon, _flow(request))
    return run_steps(REQUEST_PRELUDE, ctx), ctx


def test_dashboard_path_is_still_served_by_the_dashboard(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, OLLAMA, LLAMA)
    request = _StubRequest("/holon")
    request.method = "GET"
    outcome, ctx = _prelude(addon, request)
    assert outcome is Outcome.HALT
    assert ctx.flow.response.status_code == 200
    assert "text/html" in ctx.flow.response.headers["Content-Type"]
    assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")


def test_gemini_request_named_through_the_prelude_reaches_the_named_server(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, LLAMA, OLLAMA)
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": "project secret"}]}]})
    path = _named(OLLAMA, "/v1beta/models/gemma-local:streamGenerateContent?alt=sse")
    outcome, ctx = _prelude(addon, _StubRequest(path, text=body))
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert ctx.flow.is_gemini_bridged is True
    assert _dialled(ctx) == ("localhost", 11434, "http")
    assert ctx.flow.request.path == CHAT_PATH
    forwarded = json.loads(ctx.flow.request.text)
    assert forwarded["model"] == "gemma-local"
    assert forwarded["stream"] is True


def _assert_forwarded_unnamed(outcome: Outcome, ctx: RequestContext, expected_path: str) -> None:
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert _dialled(ctx) == ("localhost", 11434, "http")
    assert ctx.flow.request.path == expected_path
    assert "project secret" in ctx.flow.request.text


def test_one_server_base_address_without_path_reaches_it_unnamed(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, OLLAMA)
    body = json.dumps({"model": "m", "max_tokens": 16, "messages": [{"role": "user", "content": "project secret"}]})
    outcome, ctx = _prelude(addon, _StubRequest("/v1/messages", text=body))
    _assert_forwarded_unnamed(outcome, ctx, "/v1/messages")


def test_one_server_base_address_with_v1_reaches_it_unnamed(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, OLLAMA)
    outcome, ctx = _prelude(addon, _StubRequest(CHAT_PATH))
    _assert_forwarded_unnamed(outcome, ctx, CHAT_PATH)


def test_one_server_nip_io_base_address_reaches_it_unnamed(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, OLLAMA)
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": "project secret"}]}]})
    path = "/v1beta/models/gemma-local:streamGenerateContent?alt=sse"
    outcome, ctx = _prelude(addon, _StubRequest(path, host="127.0.0.1.nip.io", text=body))
    _assert_forwarded_unnamed(outcome, ctx, CHAT_PATH)
    assert ctx.flow.is_gemini_bridged is True


def test_refused_request_through_the_prelude_never_reaches_later_steps(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, OLLAMA, LLAMA)
    request = _StubRequest(CHAT_PATH)
    outcome, ctx = _prelude(addon, request)
    assert outcome is Outcome.HALT
    assert ctx.flow.response.status_code == 421
    assert ctx.data is None
    assert request.text == OPENAI_BODY


class TestSelectionRule:
    def test_path_without_prefix_names_no_server(self) -> None:
        assert read_server_name(CHAT_PATH) == ServerName(None, CHAT_PATH)

    @pytest.mark.parametrize(
        ("path", "target", "remaining"),
        [
            ("/holon-local/localhost:11434/v1/x", OLLAMA, "/v1/x"),
            ("/holon-local/LOCALHOST:11434", OLLAMA, "/"),
            ("/holon-local/localhost:11434?a=1", OLLAMA, "/?a=1"),
            ("/holon-local/[::1]:11434/v1", LocalTarget("::1", 11434), "/v1"),
        ],
    )
    def test_name_and_remaining_path_are_read(self, path: str, target: LocalTarget, remaining: str) -> None:
        assert read_server_name(path) == ServerName(target, remaining)

    def test_named_server_must_match_host_and_port(self) -> None:
        servers = ((OLLAMA,), (LAN,))
        chosen = choose_local_server(ServerName(LAN, "/"), servers)
        assert chosen is not None and chosen.target == LAN
        refused = choose_local_server(ServerName(LocalTarget("10.0.0.7", 11434), "/"), servers)
        assert refused is not None and refused.target is None and refused.status == 421

    def test_unnamed_request_without_servers_keeps_behaviour(self) -> None:
        assert choose_local_server(ServerName(None, "/"), ()) is None

    def test_portless_legacy_declaration_refuses_an_unnamed_request_instead_of_dialling_the_proxy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "custom-host")
        outcome, ctx = _route(CHAT_PATH)
        assert outcome is Outcome.HALT
        assert ctx.flow.response.status_code == 421
        assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")
        message = json.loads(ctx.flow.response.content)["error"]["message"]
        assert PORTLESS_REFUSAL.format(host="custom-host") in message

    @pytest.mark.parametrize("spec", ["localhost", "localhost;"])
    def test_single_portless_server_refuses_an_unnamed_request_to_the_proxy_port(
        self, monkeypatch: pytest.MonkeyPatch, spec: str
    ) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", spec)
        outcome, ctx = _route(CHAT_PATH)
        assert outcome is Outcome.HALT
        assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")
        message = json.loads(ctx.flow.response.content)["error"]["message"]
        assert PORTLESS_REFUSAL.format(host="localhost") in message

    def test_named_request_for_the_portless_spelling_beside_a_named_server_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost;127.0.0.1:8081;")
        outcome, ctx = _route(_named(OLLAMA))
        assert outcome is Outcome.HALT
        assert ctx.flow.response.status_code == 421
        assert _dialled(ctx) == ("127.0.0.1", PROXY_PORT, "http")
        message = json.loads(ctx.flow.response.content)["error"]["message"]
        assert PORTLESS_REFUSAL.format(host="localhost") in message
        _, named = _route(_named(LLAMA))
        assert _dialled(named) == ("127.0.0.1", 8081, "http")

    def test_request_to_a_portless_server_itself_is_left_to_the_connect_rewrite(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost")
        default_port_request = _StubRequest(CHAT_PATH, host="localhost", port=80)
        ctx = RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), _flow(default_port_request))
        assert route_local_target(ctx) is Outcome.CONTINUE
        assert ctx.flow.response is None
        assert _dialled(ctx) == ("localhost", 80, "http")

        other_port_request = _StubRequest(CHAT_PATH, host="localhost", port=11434)
        other_ctx = RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), _flow(other_port_request))
        assert route_local_target(other_ctx) is Outcome.HALT
        assert other_ctx.flow.response.status_code == 403

    def test_refusal_names_every_declared_server_by_its_declared_spelling(self) -> None:
        servers = (_declaration(OLLAMA), _declaration(LAN))
        refusal = choose_local_server(ServerName(None, "/"), servers)
        assert refusal is not None and refusal.refusal is not None
        assert "declared local servers: [localhost:11434] [10.0.0.7:8080];" in refusal.refusal
        assert f"{LOCAL_SERVER_PATH_PREFIX}<host>:<port>/" in refusal.refusal
        assert "names its own server" in refusal.refusal

    def test_refusal_of_an_undeclared_name_gives_no_one_server_advice(self) -> None:
        refusal = choose_local_server(ServerName(LAN, "/"), (_declaration(OLLAMA),))
        assert refusal is not None and refusal.refusal is not None
        assert "names its own server" not in refusal.refusal


GARBLED_PORTS = [
    "localhost:\u00b2",
    "localhost:" + "9" * 5000,
    "localhost:\u0661\u0661\u0664\u0663\u0664",
    "[::1]:\u00b2",
]


@pytest.mark.parametrize("segment", GARBLED_PORTS, ids=["superscript", "5000-digits", "arabic-indic", "bracketed"])
def test_garbled_port_in_server_name_is_answered_400(monkeypatch: pytest.MonkeyPatch, segment: str) -> None:
    _declare(monkeypatch, OLLAMA, LLAMA)
    outcome, ctx = _route(f"{LOCAL_SERVER_PATH_PREFIX}{segment}{CHAT_PATH}")
    message = _assert_refused(outcome, ctx, 400)
    assert "unreadable local server name" in message


def test_portless_server_refusal_does_not_suggest_naming_it() -> None:
    portless = (LocalTarget("localhost"),)
    mixed = choose_local_server(ServerName(None, "/"), (portless, (LAN,)))
    assert mixed is not None and mixed.refusal is not None
    assert "[localhost] (no port, cannot be named)" in mixed.refusal
    assert f"{LOCAL_SERVER_PATH_PREFIX}<host>:<port>/" in mixed.refusal
    only_portless = choose_local_server(ServerName(LAN, "/"), (portless,))
    assert only_portless is not None and only_portless.refusal is not None
    assert "<host>:<port>/" not in only_portless.refusal
    assert "declare the local server with a port" in only_portless.refusal


def test_refusal_no_longer_says_base_addresses_cannot_name_a_server() -> None:
    refusal = choose_local_server(ServerName(None, "/"), (_declaration(OLLAMA), _declaration(LLAMA)))
    assert refusal is not None and refusal.refusal is not None
    assert "do not name" not in refusal.refusal


@pytest.mark.parametrize(
    "target", [OLLAMA, LLAMA, LAN, LocalTarget("::1", 11434), LocalTarget("model-box.lan", 9000)], ids=str
)
def test_server_name_prefix_is_read_back_as_the_same_server(target: LocalTarget) -> None:
    prefix = server_name_prefix(target)
    assert prefix == f"{LOCAL_SERVER_PATH_PREFIX}{target.canonical}"
    name = read_server_name(f"{prefix}/v1/x")
    assert (name.target, name.remaining_path, name.malformed) == (target, "/v1/x", False)


@pytest.mark.parametrize("target", [LocalTarget("localhost"), LocalTarget("0.0.0.0", 8080)], ids=str)
def test_server_name_prefix_refuses_a_server_that_cannot_be_named(target: LocalTarget) -> None:
    assert server_name_prefix(target) is None


def _in_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: True)


def test_named_loopback_server_in_container_is_dialled_through_the_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    _in_container(monkeypatch)
    _declare(monkeypatch, LAN, OLLAMA)
    _, ctx = _route(_named(OLLAMA))
    assert _dialled(ctx) == (GATEWAY_HOSTNAME, 11434, "http")


@pytest.mark.parametrize("declared", [(LAN,), (LAN, OLLAMA), (OLLAMA, LAN), (LocalTarget("localhost", 8080), LAN)])
def test_named_remote_server_in_container_is_dialled_at_its_declared_address(
    monkeypatch: pytest.MonkeyPatch, declared: tuple[LocalTarget, ...]
) -> None:
    _in_container(monkeypatch)
    _declare(monkeypatch, *declared)
    outcome, ctx = _route(_named(LAN))
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert _dialled(ctx) == ("10.0.0.7", 8080, "http")


def test_unnamed_request_with_a_single_remote_server_in_container_is_dialled_at_its_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _in_container(monkeypatch)
    _declare(monkeypatch, LAN)
    _, ctx = _route(CHAT_PATH)
    assert _dialled(ctx) == ("10.0.0.7", 8080, "http")


def _host_address_declaration(target: LocalTarget) -> str:
    route = plan_local_llm_route(
        target.canonical, merge_no_proxy_fn=lambda _env: "", detect_addrs_fn=lambda: (target.host,)
    )
    assert route is not None
    return route.container_env_value


@pytest.mark.parametrize("path", [_named(LocalTarget(HOST_ADDRESS, 11434)), CHAT_PATH], ids=["named", "unnamed"])
def test_host_address_declared_alone_in_container_is_dialled_through_the_gateway(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", _host_address_declaration(LocalTarget(HOST_ADDRESS, 11434)))
    _, ctx = _route(path)
    assert _dialled(ctx) == (GATEWAY_HOSTNAME, 11434, "http")


def test_typed_host_address_alone_is_declared_with_the_gateway_spelling(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = declare_servers_of_this_machine(f"{HOST_ADDRESS}:11434", lambda: (HOST_ADDRESS,))
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", spec)
    _, ctx = _route(_named(LocalTarget(HOST_ADDRESS, 11434)))
    assert _dialled(ctx) == (GATEWAY_HOSTNAME, 11434, "http")


def test_typed_flat_list_keeps_a_remote_server_beside_the_loopback_class_remote() -> None:
    spec = declare_servers_of_this_machine("localhost:11434,127.0.0.1:11434,10.0.0.7:11434", lambda: (HOST_ADDRESS,))
    assert LocalTarget("10.0.0.7", 11434) not in targets_on_this_machine(spec)
    assert OLLAMA in targets_on_this_machine(spec)


def test_all_loopback_typed_flat_list_is_left_flat() -> None:
    def no_detection() -> tuple[str, ...]:
        raise AssertionError("host addresses are not needed")

    assert declare_servers_of_this_machine("localhost:11434", no_detection) == "localhost:11434"


def test_old_proxy_flat_list_keeps_a_former_host_address_as_its_own_server(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = join_declared_specs("localhost:8081,127.0.0.1:8081,192.168.1.50:8081", "localhost:8081", lambda: ())
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", spec)
    _, ctx = _route(_named(LocalTarget("192.168.1.50", 8081)))
    assert _dialled(ctx) == ("192.168.1.50", 8081, "http")


def _spellings(port: int) -> tuple[LocalTarget, ...]:
    hosts = ("localhost", "127.0.0.1", "::1", GATEWAY_HOSTNAME, HOST_ADDRESS, "10.0.0.7", "203.0.113.9")
    return tuple(LocalTarget(host, port) for host in hosts)


def _means_this_machine(target: LocalTarget) -> bool:
    return target.host in ("localhost", "127.0.0.1", "::1", GATEWAY_HOSTNAME, HOST_ADDRESS)


def _expected_servers(mix: tuple[LocalTarget, ...]) -> set[frozenset[LocalTarget]]:
    here = {port: frozenset(t for t in mix if t.port == port and _means_this_machine(t)) for port in (11434, 8081)}
    return {group for group in here.values() if group} | {frozenset({t}) for t in mix if not _means_this_machine(t)}


def _assert_old_flat_list_is_regrouped(mix: tuple[LocalTarget, ...]) -> None:
    spec = join_declared_specs(",".join(t.canonical for t in mix), "", lambda: (HOST_ADDRESS,))
    servers = decode_declared_servers(spec)
    assert {frozenset(group) & set(mix) for group in servers} == _expected_servers(mix), mix
    on_this_machine = set(targets_on_this_machine(spec))
    assert {t for t in mix if _means_this_machine(t)} <= on_this_machine, mix
    assert not {t for t in mix if not _means_this_machine(t)} & on_this_machine, mix
    for target in mix:
        assert choose_local_server(ServerName(target, "/"), servers) == (target, None, 200), mix


def test_old_flat_list_in_every_order_is_this_machine_once_and_every_other_address_alone() -> None:
    for mix in itertools.permutations(_spellings(11434)):
        _assert_old_flat_list_is_regrouped(mix)


def test_old_flat_list_in_every_mix_over_two_ports_is_this_machine_once_per_port() -> None:
    for size in (1, 2, 3):
        for mix in itertools.permutations((*_spellings(11434), *_spellings(8081)), size):
            _assert_old_flat_list_is_regrouped(mix)


def test_old_flat_list_dials_a_named_private_server_where_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = join_declared_specs("localhost:11434,127.0.0.1:11434,10.0.0.7:11434", "", lambda: (HOST_ADDRESS,))
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", spec)
    _, ctx = _route(_named(LocalTarget("10.0.0.7", 11434)))
    assert _dialled(ctx) == ("10.0.0.7", 11434, "http")
    _, ctx = _route(_named(OLLAMA))
    assert _dialled(ctx) == (GATEWAY_HOSTNAME, 11434, "http")


def test_flat_list_in_container_dials_a_private_server_beside_the_loopback_class_where_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434,127.0.0.1:11434,10.0.0.7:11434")
    _assert_refused(*_route(CHAT_PATH), 421)
    _, ctx = _route(_named(LocalTarget("10.0.0.7", 11434)))
    assert _dialled(ctx) == ("10.0.0.7", 11434, "http")


def test_remote_server_in_flat_list_in_container_is_dialled_where_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    _in_container(monkeypatch)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434,10.0.0.7:11434")
    _, ctx = _route(_named(LocalTarget("10.0.0.7", 11434)))
    assert _dialled(ctx) == ("10.0.0.7", 11434, "http")


def test_only_servers_of_this_machine_are_reached_through_the_gateway() -> None:
    host_address = LocalTarget(HOST_ADDRESS, 11434)
    spec = _host_address_declaration(host_address) + encode_declared_servers((_declaration(OLLAMA), _declaration(LAN)))
    assert host_address in targets_on_this_machine(spec)
    assert OLLAMA in targets_on_this_machine(spec)
    assert LAN not in targets_on_this_machine(spec)
    assert targets_on_this_machine("10.0.0.7:8080") == ()
    assert targets_on_this_machine("localhost:11434,10.0.0.7:11434") == (OLLAMA,)
    assert LocalTarget("10.0.0.7", 11434) not in targets_on_this_machine(
        "localhost:11434,127.0.0.1:11434,10.0.0.7:11434"
    )


class _ConnectData:
    def __init__(self, host: str, port: int) -> None:
        self.server = SimpleNamespace(address=(host, port), error=None)


def test_connection_to_a_remote_server_is_not_redirected_to_the_host_gateway(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
    monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: "172.17.0.1")
    _declare(monkeypatch, OLLAMA, LAN)
    remote, loopback = _ConnectData("10.0.0.7", 8080), _ConnectData("localhost", 11434)
    addon.server_connect(remote)
    addon.server_connect(loopback)
    assert remote.server.address == ("10.0.0.7", 8080)
    assert loopback.server.address == ("172.17.0.1", 11434)


def test_unreachable_remote_server_fails_with_an_error_naming_it(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_container(monkeypatch)
    logged: list[str] = []
    monkeypatch.setattr("holon_coherence.proxy.addon.log_telemetry", logged.append)
    _declare(monkeypatch, OLLAMA, LAN)
    outcome, ctx = _prelude(addon, _StubRequest(_named(LAN)))
    assert outcome is Outcome.CONTINUE
    ctx.flow.error = SimpleNamespace(msg="Connect call failed ('10.0.0.7', 8080)")
    addon.error(ctx.flow)
    assert len(logged) == 1
    assert "local server 10.0.0.7:8080 could not be reached at 10.0.0.7:8080" in logged[0]
    assert "not sent to any other server" in logged[0]
    assert _dialled(ctx) == ("10.0.0.7", 8080, "http")


def test_error_of_a_request_without_a_local_server_is_not_reported(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged: list[str] = []
    monkeypatch.setattr("holon_coherence.proxy.addon.log_telemetry", logged.append)
    _, ctx = _prelude(addon, _StubRequest(CHAT_PATH, host="api.openai.com", port=443))
    ctx.flow.error = SimpleNamespace(msg="Connect call failed")
    addon.error(ctx.flow)
    assert logged == []


@pytest.mark.parametrize("spec", ["localhost:11434,10.0.0.7:11434", "localhost:11434,10.0.0.7:8080"])
def test_legacy_comma_list_with_two_servers_refuses_an_unnamed_request(
    monkeypatch: pytest.MonkeyPatch, spec: str
) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", spec)
    outcome, ctx = _route(CHAT_PATH)
    message = _assert_refused(outcome, ctx, 421)
    assert "2 local servers are declared" in message


def test_legacy_comma_list_with_two_servers_reaches_each_named_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "localhost:11434,10.0.0.7:11434")
    _, local = _route(_named(OLLAMA))
    _, lan = _route(_named(LocalTarget("10.0.0.7", 11434)))
    assert _dialled(local) == ("localhost", 11434, "http")
    assert _dialled(lan) == ("10.0.0.7", 11434, "http")


def test_cloud_request_with_the_callers_key_continues_unchanged_beside_a_declared_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _declare(monkeypatch, OLLAMA)
    cloud = _StubRequest("/v1/messages", host="api.anthropic.com", port=443)
    cloud.scheme = "https"
    cloud.headers["x-api-key"] = "sk-ant-real"
    ctx = RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), _flow(cloud))
    assert route_local_target(ctx) is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert (cloud.host, cloud.port, cloud.scheme, cloud.path) == ("api.anthropic.com", 443, "https", "/v1/messages")
    assert cloud.headers["x-api-key"] == "sk-ant-real"
    outcome, local = _route(_named(OLLAMA))
    assert outcome is Outcome.CONTINUE
    assert _dialled(local) == ("localhost", 11434, "http")
    assert "sk-ant-real" not in local.flow.request.headers.values()


@pytest.mark.parametrize("order", ["localhost-first", "hostname-first"])
def test_localhost_and_own_hostname_join_as_one_server_while_remote_stays_separate(
    monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    localhost_spec = encode_declared_servers((_declaration(OLLAMA),))
    own_host_route = plan_local_llm_route(
        "devbox:11434",
        detect_addrs_fn=lambda: (HOST_ADDRESS,),
        merge_no_proxy_fn=lambda _: "",
        host_name_fn=lambda: "devbox",
    )
    assert own_host_route is not None
    first, second = (
        (localhost_spec, own_host_route.container_env_value)
        if order == "localhost-first"
        else (own_host_route.container_env_value, localhost_spec)
    )
    joined = join_declared_specs(first, second, lambda: (HOST_ADDRESS,))
    assert len(decode_declared_servers(joined)) == 1
    assert LocalTarget("devbox", 11434) in targets_on_this_machine(joined)
    assert OLLAMA in targets_on_this_machine(joined)

    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", joined)
    outcome, ctx = _route(CHAT_PATH)
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert ctx.flow.request.port == 11434

    flat_with_own = declare_servers_of_this_machine(
        "localhost:11434,devbox:11434,lanbox:11434", lambda: (), host_name=lambda: "DevBox"
    )
    assert len(decode_declared_servers(flat_with_own)) == 2
    assert LocalTarget("devbox", 11434) in targets_on_this_machine(flat_with_own)
    assert LocalTarget("lanbox", 11434) not in targets_on_this_machine(flat_with_own)
