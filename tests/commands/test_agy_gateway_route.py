from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from holon_coherence.commands.agy_gateway_route import (
    AGY_GATEWAY_PLACEHOLDER_KEY,
    AgyGatewayRoute,
    agy_argument_refusal,
    endpoint_reachable_from_host,
    plan_agy_gateway_route,
)
from holon_coherence.commands.agy_version_probe import LOOPBACK_NO_PROXY, AgyProbeContext
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.commands.start import plan_local_llm_route
from holon_coherence.host_local import LocalTarget
from tests.recorder import Recorder

GATEWAY_MODULE = "holon_coherence.commands.agy_gateway_route"
AGY_CALLS_FILE = "agy-calls.log"
CLOSED_PORT = 9
LOCALHOST_8081_SERVER_PATH = "/holon-local/localhost:8081"
EXPECTED_GATEWAY_ENV = {
    "AGY_LLM_GATEWAY_URL": "http://127.0.0.1:8080",
    "AGY_LLM_GATEWAY_API_KEY": AGY_GATEWAY_PLACEHOLDER_KEY,
    "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai",
    "AGY_LLM_GATEWAY_MODELS": "qwen-x",
    "AGY_DISABLE_AUTO_UPDATE": "1",
}
KEY_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "AGY_USER_TOKEN", "HOLON_AGENT_KEY")
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
HOSTILE_CALLER_ENV = {
    "AGY_LLM_GATEWAY_URL": "https://cloud.example",
    "AGY_LLM_GATEWAY_PROXY_URL": "http://proxy.example:3128",
    "AGY_LLM_GATEWAY_API_KEY": "cloud-key",
    "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "gemini",
    "AGY_LLM_GATEWAY_MODELS": "gemini-3-pro",
    "AGY_SHARED_SERVER": "1",
    "AGY_DISABLE_AUTO_UPDATE": "0",
    **dict.fromkeys(PROXY_VARIABLES, "http://proxy.example:3128"),
    "NO_PROXY": "*",
    "no_proxy": ".googleapis.com",
    **{name: f"real-{name.lower()}" for name in KEY_VARIABLES},
}


def expected_route_env(
    port: int = 8080, model: str = "qwen-x", closed_port: int = CLOSED_PORT, server_path: str = ""
) -> dict[str, str]:
    return {
        **EXPECTED_GATEWAY_ENV,
        "AGY_LLM_GATEWAY_URL": f"http://127.0.0.1:{port}{server_path}",
        "AGY_LLM_GATEWAY_MODELS": model,
        **dict.fromkeys(PROXY_VARIABLES, f"http://127.0.0.1:{closed_port}"),
        "NO_PROXY": LOOPBACK_NO_PROXY,
        "no_proxy": LOOPBACK_NO_PROXY,
    }


def route_guarded_names(env: dict[str, str]) -> dict[str, str]:
    guarded = {*PROXY_VARIABLES, "NO_PROXY", "no_proxy", *KEY_VARIABLES}
    return {name: value for name, value in env.items() if name in guarded or name.upper().startswith("AGY_")}


def install_fake_agy(
    root: Path, version: str | None = "1.6.4", binary_name: str = "agy", version_answer: str | None = None
) -> Path:
    bin_dir = root / "agy-install" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    answer = version_answer or (f"printf '%s\\n' '{version}'" if version is not None else "exit 0")
    binary = bin_dir / binary_name
    binary.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{root / AGY_CALLS_FILE}'\n"
        f'if [ "$1" = "--version" ]; then\n{answer}\nexit 0\nfi\nexit 99\n',
        encoding="utf-8",
    )
    binary.chmod(0o755)
    return binary


def agy_calls(root: Path) -> list[str]:
    calls_file = root / AGY_CALLS_FILE
    return calls_file.read_text(encoding="utf-8").splitlines() if calls_file.exists() else []


def local_route(base: str = "localhost:8081") -> LocalLlmRoute:
    route = plan_local_llm_route(base, detect_addrs_fn=lambda: ())
    assert route is not None
    return route


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))


@pytest.fixture
def host_reaches_endpoint(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    reach = Recorder.returning(True)
    monkeypatch.setattr(f"{GATEWAY_MODULE}.endpoint_reachable_from_host", reach)
    return reach


def test_child_env_replaces_hostile_gateway_proxy_and_key_values() -> None:
    caller_env = {"PATH": "/usr/bin:/bin", "SSL_CERT_FILE": "/ca.pem", **HOSTILE_CALLER_ENV}
    child_env = AgyGatewayRoute(port=8080, model="qwen-x").child_env(caller_env, CLOSED_PORT)
    assert route_guarded_names(child_env) == expected_route_env()
    assert {child_env["PATH"], child_env["SSL_CERT_FILE"]} == {"/usr/bin:/bin", "/ca.pem"}
    assert not any(value.startswith("real-") for value in child_env.values())


def test_child_env_names_the_local_server_over_a_hostile_gateway_address() -> None:
    caller_env = {**HOSTILE_CALLER_ENV, "AGY_LLM_GATEWAY_URL": "http://127.0.0.1:8080/holon-local/10.9.9.9:1"}
    route = AgyGatewayRoute(port=8080, model="qwen-x", server_path=LOCALHOST_8081_SERVER_PATH)
    child_env = route.child_env(caller_env, CLOSED_PORT)
    assert route_guarded_names(child_env) == expected_route_env(server_path=LOCALHOST_8081_SERVER_PATH)


ACCEPTED_LAUNCH_FORMS: list[tuple[str, list[str], list[str]]] = [
    ("interactive", [], []),
    ("short-print", ["-p", "x"], ["-p", "x"]),
    ("print-inline", ["--print=x"], ["--print=x"]),
    ("single-dash-prompt", ["-prompt", "x"], ["-prompt", "x"]),
    ("prompt-interactive-short", ["-i", "x"], ["-i", "x"]),
    ("prompt-interactive-inline", ["--prompt-interactive=x"], ["--prompt-interactive=x"]),
    ("declared-model", ["--model", "qwen-x"], []),
    ("single-dash-model-inline", ["-model=qwen-x", "-p", "x"], ["-p", "x"]),
    ("repeated-declared-model", ["--model", "qwen-x", "--model=qwen-x"], []),
    ("no-server", ["--no-server"], []),
    ("single-dash-no-server", ["-no-server", "-p", "x"], ["-p", "x"]),
    ("no-server-true", ["--no-server=true"], []),
    ("leading-separator", ["--", "-p", "x"], ["-p", "x"]),
    ("prompt-text-starting-with-dash", ["-p", "--model other"], ["-p", "--model other"]),
    ("prompt-text-is-an-option-word", ["--prompt", "--settings"], ["--prompt", "--settings"]),
]
REFUSED_LAUNCH_FORMS: list[tuple[str, list[str], str]] = [
    ("update", ["update"], "the argument 'update' is not accepted"),
    ("login", ["login"], "the argument 'login' is not accepted"),
    ("models", ["models"], "the argument 'models' is not accepted"),
    ("install", ["install"], "the argument 'install' is not accepted"),
    ("plugin", ["plugin", "add", "x"], "the argument 'plugin' is not accepted"),
    ("unknown-word", ["frobnicate"], "the argument 'frobnicate' is not accepted"),
    ("word-after-prompt", ["-p", "x", "update"], "the argument 'update' is not accepted"),
    ("other-model", ["--model", "other"], "name the model 'other'"),
    ("single-dash-other-model-inline", ["-model=other"], "name the model 'other'"),
    ("repeated-model-other", ["--model", "qwen-x", "--model", "other"], "name the model 'other'"),
    ("short-model", ["-m", "qwen-x"], "the argument '-m' is not accepted"),
    ("settings", ["--settings", "x"], "the argument '--settings' is not accepted"),
    ("config-inline", ["--config=x"], "the argument '--config=x' is not accepted"),
    ("server", ["--server"], "the argument '--server' is not accepted"),
    ("no-server-false", ["--no-server=false"], "the argument '--no-server=false' is not accepted"),
    ("prompt-without-text", ["-p"], "give -p no value"),
    ("prompt-with-empty-text", ["--print="], "give --print= no value"),
    ("model-without-value", ["-p", "x", "--model"], "give --model no value"),
    ("unknown-option", ["--yolo"], "the argument '--yolo' is not accepted"),
    ("second-separator", ["--", "--", "-p", "x"], "the argument '--' is not accepted"),
    ("lone-dash", ["-"], "the argument '-' is not accepted"),
    ("triple-dash", ["---p", "x"], "the argument '---p' is not accepted"),
]


@pytest.mark.parametrize(
    ("agent_args", "expected_tail"),
    [row[1:] for row in ACCEPTED_LAUNCH_FORMS],
    ids=[row[0] for row in ACCEPTED_LAUNCH_FORMS],
)
def test_accepted_launch_forms_start_with_model_and_no_server_first(
    agent_args: list[str], expected_tail: list[str]
) -> None:
    assert agy_argument_refusal(agent_args, "qwen-x") is None
    command = AgyGatewayRoute(port=8080, model="qwen-x").launch_command("/opt/agy", agent_args)
    assert command == ["/opt/agy", "--model", "qwen-x", "--no-server", *expected_tail]


@pytest.mark.parametrize(
    ("agent_args", "reason"),
    [row[1:] for row in REFUSED_LAUNCH_FORMS],
    ids=[row[0] for row in REFUSED_LAUNCH_FORMS],
)
def test_refused_launch_forms_name_the_argument(agent_args: list[str], reason: str) -> None:
    refusal = agy_argument_refusal(agent_args, "qwen-x")
    assert refusal is not None
    assert reason in refusal


def test_host_reachability_connects_once_and_closes() -> None:
    connection = Recorder.returning(None)
    connect = Recorder.returning(type("Connection", (), {"close": connection})())
    assert endpoint_reachable_from_host(LocalTarget("localhost", 8081), connect) is True
    assert connect.calls == [((("localhost", 8081),), {"timeout": 3.0})]
    assert len(connection.calls) == 1


def test_host_reachability_is_false_on_connection_error() -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionRefusedError("refused")

    assert endpoint_reachable_from_host(LocalTarget("localhost", 8081), refuse) is False


def test_host_reachability_is_false_without_port() -> None:
    connect = Recorder.returning(None)
    assert endpoint_reachable_from_host(LocalTarget("localhost"), connect) is False
    assert connect.calls == []


def probe_context(binary: Path | str = "/opt/agy/bin/agy") -> AgyProbeContext:
    return AgyProbeContext(str(binary), {"PATH": "/usr/bin:/bin"}, CLOSED_PORT)


def test_planner_returns_route_when_everything_is_set_up(tmp_path: Path, host_reaches_endpoint: Recorder) -> None:
    binary = install_fake_agy(tmp_path)
    planned = plan_agy_gateway_route(
        agent_args=["-p", "x"], model="qwen-x", port=8080, route=local_route(), probe=probe_context(binary)
    )
    assert planned == AgyGatewayRoute(port=8080, model="qwen-x", server_path=LOCALHOST_8081_SERVER_PATH)
    assert host_reaches_endpoint.calls == [((LocalTarget("localhost", 8081),), {})]
    assert agy_calls(tmp_path) == ["--version"]


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"model": None}, "no local model id is declared"),
        ({"model": ""}, "no local model id is declared"),
        ({"agent_args": ["--model", "other"]}, "name the model 'other'"),
        ({"agent_args": ["--settings=/tmp/s.json"]}, "the argument '--settings=/tmp/s.json' is not accepted"),
        ({"agent_args": ["update"]}, "the argument 'update' is not accepted"),
        ({"route": None}, "is not usable"),
        ({"route": "portless"}, "names no port"),
        ({"port": 8081}, "is the proxy port"),
        ({"reachable": False}, "is not reachable"),
    ],
)
def test_planner_refuses_before_the_version_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any], reason: str
) -> None:
    monkeypatch.setattr(
        f"{GATEWAY_MODULE}.endpoint_reachable_from_host", Recorder.returning(overrides.pop("reachable", True))
    )
    version_probe = Recorder.returning(None)
    monkeypatch.setattr(f"{GATEWAY_MODULE}.agy_version_refusal", version_probe)
    route = overrides.pop("route", local_route())
    options: dict[str, Any] = {
        "agent_args": [],
        "model": "qwen-x",
        "port": 8080,
        "route": local_route("localhost") if route == "portless" else route,
        "probe": probe_context(install_fake_agy(tmp_path)),
        **overrides,
    }
    refusal = plan_agy_gateway_route(**options)
    assert isinstance(refusal, str)
    assert reason in refusal
    assert "Nothing was started and nothing was sent." in refusal
    assert version_probe.calls == []
    assert agy_calls(tmp_path) == []


@pytest.mark.parametrize(
    ("version", "reason"),
    [("1.6.3", "agy 1.6.3 is older than 1.6.4"), ("agy 1.6.4", "printed 'agy 1.6.4' instead of one version")],
)
def test_planner_refuses_a_bad_version_answer_last(
    tmp_path: Path, host_reaches_endpoint: Recorder, version: str, reason: str
) -> None:
    binary = install_fake_agy(tmp_path, version)
    refusal = plan_agy_gateway_route(
        agent_args=[], model="qwen-x", port=8080, route=local_route(), probe=probe_context(binary)
    )
    assert isinstance(refusal, str)
    assert reason in refusal
    assert len(host_reaches_endpoint.calls) == 1
    assert agy_calls(tmp_path) == ["--version"]
