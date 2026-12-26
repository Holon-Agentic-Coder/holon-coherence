from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from urllib.parse import urlsplit

import pytest

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS
from holon_coherence.commands.agents import build_agent_env, run_agent
from holon_coherence.commands.agy_gateway_route import AgyGatewayRoute
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.commands.local_server_handshake import name_local_server
from holon_coherence.commands.start import plan_local_llm_route
from holon_coherence.host_local import LocalTarget, decode_declared_servers, encode_declared_servers
from holon_coherence.proxy.steps.base import Outcome, ProxyAddon, RequestContext
from holon_coherence.proxy.steps.route_local_target import route_local_target
from holon_coherence.proxy_capability import capability_document
from tests.commands.test_agents import _AGENTS_MODULE, _RunnerSpies
from tests.commands.test_agy_gateway_route import LOCALHOST_8081_SERVER_PATH
from tests.commands.test_local_model_forwarding import LIFECYCLE, _fake_host
from tests.recorder import Recorder

ROUTE_MODULE = "holon_coherence.proxy.steps.route_local_target"
PROXY_PORT = 8080
CLOSED_PORT = 9
HOST_ADDRESS = "192.168.2.13"
MODEL = "m"

API_PATHS: dict[str, str] = {
    "ANTHROPIC_BASE_URL": "/v1/messages",
    "OPENAI_BASE_URL": "/chat/completions",
    "AGY_GATEWAY_URL": f"/v1beta/models/{MODEL}:generateContent",
    "AGY_LLM_GATEWAY_URL": "/v1/chat/completions",
}
ADDRESS_VARS: dict[str, tuple[str, ...]] = {
    "agy": ("AGY_GATEWAY_URL", "AGY_LLM_GATEWAY_URL"),
    "claude": ("ANTHROPIC_BASE_URL",),
    "codex": ("OPENAI_BASE_URL",),
    "opencode": ("OPENAI_BASE_URL",),
    "pi": ("OPENAI_BASE_URL",),
}
UNPREFIXED_ADDRESSES: dict[str, str] = {
    "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{PROXY_PORT}",
    "OPENAI_BASE_URL": f"http://127.0.0.1:{PROXY_PORT}/v1",
    "AGY_GATEWAY_URL": f"http://127.0.0.1.nip.io:{PROXY_PORT}",
    "AGY_LLM_GATEWAY_URL": f"http://127.0.0.1:{PROXY_PORT}",
}
SERVER_PAIRS = {
    "ports": ("localhost:11434", "127.0.0.1:8081"),
    "same-port": ("localhost:9000", "10.0.0.7:9000"),
    "loopback-and-lan": ("[::1]:11434", "http://10.0.0.7:8081/v1"),
}
CLEARED_ENV_VARS = (
    "HOLON_AGENT_KEY",
    "HOLON_LOCAL_LLM_BASE",
    "HOLON_LOCAL_LLM_ENDPOINT",
    "HOLON_HOST_LOCAL_HOSTS",
    "HOLON_PROXY_PORT",
    "HOLON_AGY_MODEL",
    "HOLON_LOCAL_MODEL",
    "GOOGLE_GEMINI_BASE_URL",
    "AGY_MODEL",
    "ANTHROPIC_MODEL",
    "OPENAI_MODEL",
    *API_PATHS,
)


class _StubRequest:
    def __init__(self, host: str, port: int, path: str) -> None:
        self.host = host
        self.port = port
        self.scheme = "http"
        self.path = path
        self.method = "POST"
        self.headers: dict[str, str] = {"Content-Type": "application/json"}
        self.text = "{}"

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


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    for var in CLEARED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: False)


def _plan(base: str) -> LocalLlmRoute:
    route = plan_local_llm_route(base, detect_addrs_fn=lambda: (HOST_ADDRESS,), merge_no_proxy_fn=lambda _: "")
    assert route is not None
    return route


def _session_addresses(agent: str, base: str, route: LocalLlmRoute) -> dict[str, str]:
    env = build_agent_env(agent, PROXY_PORT, model=MODEL, local_llm_base=base, server_path=route.server_path)
    addresses = {var: env[var] for var in ADDRESS_VARS[agent] if var in env}
    if agent == "agy":
        gateway_env = AgyGatewayRoute(PROXY_PORT, MODEL, route.server_path).child_env(env, CLOSED_PORT)
        addresses["AGY_LLM_GATEWAY_URL"] = gateway_env["AGY_LLM_GATEWAY_URL"]
    return addresses


def _route_address(var: str, address: str) -> tuple[Outcome, RequestContext]:
    parts = urlsplit(address)
    assert parts.hostname is not None and parts.port is not None
    request = _StubRequest(parts.hostname, parts.port, f"{parts.path}{API_PATHS[var]}")
    flow = SimpleNamespace(id="flow-1", request=request, response=None)
    ctx = RequestContext.from_flow(cast(ProxyAddon, _StubAddon()), flow)
    return route_local_target(ctx), ctx


def _declare(monkeypatch: pytest.MonkeyPatch, *routes: LocalLlmRoute) -> None:
    servers = tuple(group for route in routes for group in decode_declared_servers(route.container_env_value))
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers(servers))


def _assert_reaches(var: str, address: str, route: LocalLlmRoute) -> None:
    outcome, ctx = _route_address(var, address)
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    request = ctx.flow.request
    assert LocalTarget(request.host, request.port) in route.targets
    assert request.port == route.target.port
    assert request.path == urlsplit(address).path.removeprefix(route.server_path) + API_PATHS[var]


@pytest.mark.parametrize("order", ["a-b", "b-a"])
@pytest.mark.parametrize("pair", list(SERVER_PAIRS))
@pytest.mark.parametrize("agent", SUPPORTED_AGENTS)
def test_each_session_reaches_its_own_server_in_both_orders(
    monkeypatch: pytest.MonkeyPatch, agent: str, pair: str, order: str
) -> None:
    bases = SERVER_PAIRS[pair]
    routes = {base: _plan(base) for base in bases}
    declared = [routes[base] for base in (bases if order == "a-b" else reversed(bases))]
    _declare(monkeypatch, *declared)
    for base, route in routes.items():
        addresses = _session_addresses(agent, base, route)
        assert set(addresses) == set(ADDRESS_VARS[agent])
        for var, address in addresses.items():
            _assert_reaches(var, address, route)


@pytest.mark.parametrize("agent", SUPPORTED_AGENTS)
def test_without_local_endpoint_every_address_is_unchanged(agent: str) -> None:
    env = build_agent_env(agent, PROXY_PORT, model=MODEL)
    assert not set(API_PATHS) & set(env)
    if agent == "agy":
        gateway_env = AgyGatewayRoute(PROXY_PORT, MODEL).child_env(env, CLOSED_PORT)
        assert gateway_env["AGY_LLM_GATEWAY_URL"] == UNPREFIXED_ADDRESSES["AGY_LLM_GATEWAY_URL"]


@pytest.mark.parametrize("agent", SUPPORTED_AGENTS)
def test_portless_endpoint_keeps_the_unprefixed_address(agent: str) -> None:
    route = _plan("localhost")
    assert route.target.port is None
    assert route.server_path == ""
    env = build_agent_env(agent, PROXY_PORT, model=MODEL, local_llm_base="localhost", server_path=route.server_path)
    for var in ADDRESS_VARS[agent]:
        if var in env:
            assert env[var] == UNPREFIXED_ADDRESSES[var]


@pytest.mark.parametrize("hostile", ["http://127.0.0.1:8080/holon-local/10.9.9.9:1/v1", "http://evil.example/"])
@pytest.mark.parametrize("agent", SUPPORTED_AGENTS)
def test_hostile_calling_address_is_overwritten(monkeypatch: pytest.MonkeyPatch, agent: str, hostile: str) -> None:
    for var in API_PATHS:
        monkeypatch.setenv(var, hostile)
    base = "localhost:11434"
    route = _plan(base)
    _declare(monkeypatch, route, _plan("10.9.9.9:1"))
    addresses = _session_addresses(agent, base, route)
    for var, address in addresses.items():
        assert address != hostile
        assert route.server_path in address
        _assert_reaches(var, address, route)


@pytest.mark.parametrize(
    ("base", "server_path"),
    [
        ("localhost:11434", "/holon-local/localhost:11434"),
        ("127.0.0.1:11434", "/holon-local/127.0.0.1:11434"),
        ("[::1]:11434", "/holon-local/127.0.0.1:11434"),
        (f"http://{HOST_ADDRESS}:8081/v1", f"/holon-local/{HOST_ADDRESS}:8081"),
        ("[fd00::5]:8080", ""),
    ],
)
def test_session_name_for_name_loopback_and_ipv6_endpoints(
    monkeypatch: pytest.MonkeyPatch, base: str, server_path: str
) -> None:
    route = _plan(base)
    assert route.server_path == server_path
    if not server_path:
        return
    _declare(monkeypatch, _plan("10.0.0.7:9000"), route)
    env = build_agent_env("claude", PROXY_PORT, model=MODEL, local_llm_base=base, server_path=route.server_path)
    _assert_reaches("ANTHROPIC_BASE_URL", env["ANTHROPIC_BASE_URL"], route)


@pytest.mark.parametrize(
    ("local_llm_base", "server_path"), [(None, ""), ("localhost:8081", LOCALHOST_8081_SERVER_PATH)]
)
def test_launch_hands_the_route_server_path_to_the_agent_env(
    monkeypatch: pytest.MonkeyPatch, local_llm_base: str | None, server_path: str
) -> None:
    monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
    monkeypatch.delenv("HOLON_LOCAL_LLM_ENDPOINT", raising=False)
    _RunnerSpies(monkeypatch)
    build = Recorder.returning({})
    monkeypatch.setattr(f"{_AGENTS_MODULE}.build_agent_env", build)
    assert run_agent("claude", [], port=8080, local_llm_base=local_llm_base) == 0
    ((_, kwargs),) = build.calls
    assert kwargs["server_path"] == server_path


def _path_dropping_agy_client(gateway_url: str) -> str:
    parts = urlsplit(gateway_url)
    return f"{parts.scheme}://{parts.hostname}:{parts.port}"


@pytest.mark.parametrize("order", ["a-b", "b-a"])
def test_agy_client_that_drops_the_path_reaches_the_single_server_or_is_refused(
    monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    own, other = _plan("localhost:11434"), _plan("127.0.0.1:8081")
    gateway_url = _session_addresses("agy", "localhost:11434", own)["AGY_LLM_GATEWAY_URL"]
    assert own.server_path in gateway_url
    dropped = _path_dropping_agy_client(gateway_url)

    _declare(monkeypatch, own)
    _assert_reaches("AGY_LLM_GATEWAY_URL", dropped, own)

    _declare(monkeypatch, *((own, other) if order == "a-b" else (other, own)))
    outcome, ctx = _route_address("AGY_LLM_GATEWAY_URL", dropped)
    assert outcome is Outcome.HALT
    assert ctx.flow.response.status_code == 421
    assert (ctx.flow.request.host, ctx.flow.request.port) == ("127.0.0.1", PROXY_PORT)


class TestLocalServerNamesHandshake:
    HANDSHAKE = "holon_coherence.commands.local_server_handshake.fetch_capability"

    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))

    @pytest.mark.parametrize("agent", ["claude", "codex"])
    def test_older_proxy_is_refused_before_the_agent_starts(self, monkeypatch: pytest.MonkeyPatch, agent: str) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        monkeypatch.setattr(self.HANDSHAKE, lambda _port: None)
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.is_port_in_use", Recorder.returning(True))
        with pytest.raises(CommandExit) as exc_info:
            run_agent(agent, ["-p", "x"], port=8080, local_llm_base="localhost:8081")
        assert "stop it with `holon-coherence stop`, then run `holon-coherence start --build`" in (
            exc_info.value.message or ""
        )
        assert execute.calls == []

    def test_newer_proxy_lets_the_agent_start_with_its_named_server(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        probe = Recorder.returning(capability_document())
        monkeypatch.setattr(self.HANDSHAKE, probe)
        assert run_agent("claude", ["-p", "x"], port=8080, local_llm_base="localhost:8081") == 0
        assert probe.calls == [((8080,), {})]
        (_, env), _ = execute.calls[0]
        assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080/holon-local/localhost:8081"

    def test_without_a_local_endpoint_the_proxy_is_not_asked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        probe = Recorder.returning(None)
        monkeypatch.setattr(self.HANDSHAKE, probe)
        assert run_agent("claude", ["-p", "x"], port=8080) == 0
        assert probe.calls == []
        assert len(execute.calls) == 1


def test_this_machines_host_name_is_declared_and_reached_as_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    route = plan_local_llm_route(
        "devbox:11434",
        detect_addrs_fn=lambda: ("192.168.1.5",),
        merge_no_proxy_fn=lambda _: "",
        host_name_fn=lambda: "DevBox",
    )
    assert route is not None
    (group,) = decode_declared_servers(route.container_env_value)
    assert LocalTarget("host.docker.internal", 11434) in group
    _declare(monkeypatch, route, _plan("10.0.0.7:9000"))
    monkeypatch.setattr(importlib.import_module(ROUTE_MODULE), "in_container", lambda: True)
    outcome, ctx = _route_address("OPENAI_BASE_URL", f"http://127.0.0.1:{PROXY_PORT}/holon-local/devbox:11434/v1")
    assert outcome is Outcome.CONTINUE
    assert (ctx.flow.request.host, ctx.flow.request.port) == ("host.docker.internal", 11434)


def test_another_host_name_is_not_this_machine() -> None:
    route = plan_local_llm_route(
        "lanbox:11434", detect_addrs_fn=tuple, merge_no_proxy_fn=lambda _: "", host_name_fn=lambda: "devbox"
    )
    assert route is not None
    assert decode_declared_servers(route.container_env_value) == ((LocalTarget("lanbox", 11434),),)


def test_loopback_ipv6_endpoint_is_named_by_127_0_0_1_on_the_agent_and_run_paths() -> None:
    agent_env = build_agent_env(
        "claude", PROXY_PORT, model=MODEL, local_llm_base="[::1]:11434", server_path=_plan("[::1]:11434").server_path
    )
    run_env: dict[str, str] = {}
    name_local_server(run_env, "claude", PROXY_PORT, "[::1]:11434")
    expected = f"http://127.0.0.1:{PROXY_PORT}/holon-local/127.0.0.1:11434"
    assert agent_env["ANTHROPIC_BASE_URL"] == expected
    assert run_env["ANTHROPIC_BASE_URL"] == expected


@pytest.mark.parametrize(
    "host_addresses",
    [("10.0.0.5",), ("100.64.0.1",), ("10.0.0.5", "100.64.0.1"), ("192.168.2.13",)],
)
def test_loopback_ipv6_endpoint_keeps_127_0_0_1_name_regardless_of_host_addresses(
    monkeypatch: pytest.MonkeyPatch, host_addresses: tuple[str, ...]
) -> None:
    route = plan_local_llm_route("[::1]:11434", detect_addrs_fn=lambda: host_addresses, merge_no_proxy_fn=lambda _: "")
    assert route is not None
    assert route.server_path == "/holon-local/127.0.0.1:11434"
    _declare(monkeypatch, _plan("10.0.0.7:9000"), route)
    agent_env = build_agent_env(
        "claude", PROXY_PORT, model=MODEL, local_llm_base="[::1]:11434", server_path=route.server_path
    )
    run_env: dict[str, str] = {}
    name_local_server(run_env, "claude", PROXY_PORT, "[::1]:11434")
    expected = f"http://127.0.0.1:{PROXY_PORT}/holon-local/127.0.0.1:11434"
    assert agent_env["ANTHROPIC_BASE_URL"] == expected
    assert run_env["ANTHROPIC_BASE_URL"] == expected
    _assert_reaches("ANTHROPIC_BASE_URL", agent_env["ANTHROPIC_BASE_URL"], route)
    _assert_reaches("ANTHROPIC_BASE_URL", run_env["ANTHROPIC_BASE_URL"], route)


@pytest.mark.parametrize("order", ["localhost-first", "hostname-first"])
def test_localhost_and_own_hostname_on_same_port_count_as_one_server(
    monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    localhost_route = plan_local_llm_route(
        "localhost:11434", detect_addrs_fn=lambda: (HOST_ADDRESS,), merge_no_proxy_fn=lambda _: ""
    )
    hostname_route = plan_local_llm_route(
        "devbox:11434",
        detect_addrs_fn=lambda: (HOST_ADDRESS,),
        merge_no_proxy_fn=lambda _: "",
        host_name_fn=lambda: "DevBox",
    )
    assert localhost_route is not None and hostname_route is not None
    pair = (localhost_route, hostname_route) if order == "localhost-first" else (hostname_route, localhost_route)
    _declare(monkeypatch, *pair)
    outcome, ctx = _route_address("OPENAI_BASE_URL", f"http://127.0.0.1:{PROXY_PORT}/v1")
    assert outcome is Outcome.CONTINUE
    assert ctx.flow.response is None
    assert ctx.flow.request.port == 11434

    remote_route = plan_local_llm_route(
        "lanbox:11434", detect_addrs_fn=tuple, merge_no_proxy_fn=lambda _: "", host_name_fn=lambda: "devbox"
    )
    assert remote_route is not None
    _declare(monkeypatch, *pair, remote_route)
    refused, refused_ctx = _route_address("OPENAI_BASE_URL", f"http://127.0.0.1:{PROXY_PORT}/v1")
    assert refused is Outcome.HALT
    assert refused_ctx.flow.response.status_code == 421
    _assert_reaches("OPENAI_BASE_URL", f"http://127.0.0.1:{PROXY_PORT}/holon-local/devbox:11434/v1", hostname_route)
    _assert_reaches("OPENAI_BASE_URL", f"http://127.0.0.1:{PROXY_PORT}/holon-local/lanbox:11434/v1", remote_route)
