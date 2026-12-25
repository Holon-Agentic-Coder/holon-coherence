from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from holon_coherence.commands.agents import build_agent_env, run_agent
from tests.commands.test_agy_gateway_route import (
    EXPECTED_GATEWAY_ENV,
    GATEWAY_MODULE,
    LOCALHOST_8081_SERVER_PATH,
    agy_calls,
    expected_route_env,
    install_fake_agy,
    route_guarded_names,
)
from tests.recorder import Recorder

CLEARED_ENV_VARS: tuple[str, ...] = (
    "HOLON_AGENT_KEY",
    "HOLON_LOCAL_LLM_BASE",
    "HOLON_LOCAL_LLM_ENDPOINT",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "AGY_USER_TOKEN",
    "OPENCODE_API_KEY",
    "PI_API_KEY",
    # why: build_agent_env copies os.environ, so ambient endpoint/model exports must be cleared.
    "ANTHROPIC_BASE_URL",
    "AGY_GATEWAY_URL",
    "OPENAI_BASE_URL",
    "GOOGLE_GEMINI_BASE_URL",
    "ANTHROPIC_MODEL",
    "AGY_MODEL",
    "OPENAI_MODEL",
    *EXPECTED_GATEWAY_ENV,
)

AGY_GATEWAY_URL_WITH_PROXY_PORT = "http://127.0.0.1.nip.io:8080"
ANTHROPIC_BASE_URL_WITH_PROXY_PORT = "http://127.0.0.1:8080"
OPENAI_BASE_URL_WITH_PROXY_PORT = "http://127.0.0.1:8080/v1"
NAMED_ANTHROPIC_BASE_URL = f"http://127.0.0.1:8080{LOCALHOST_8081_SERVER_PATH}"
NAMED_OPENAI_BASE_URL = f"http://127.0.0.1:8080{LOCALHOST_8081_SERVER_PATH}/v1"

LOCAL_LLM_ENV_MATRIX: tuple[tuple[str, str | None, dict[str, str], tuple[str, ...]], ...] = (
    ("agy", None, {"AGY_GATEWAY_URL": AGY_GATEWAY_URL_WITH_PROXY_PORT}, ("AGY_MODEL", "GOOGLE_GEMINI_BASE_URL")),
    (
        "agy",
        "local-model",
        {"AGY_GATEWAY_URL": AGY_GATEWAY_URL_WITH_PROXY_PORT, "AGY_MODEL": "local-model"},
        ("GOOGLE_GEMINI_BASE_URL",),
    ),
    (
        "claude",
        None,
        {
            "ANTHROPIC_BASE_URL": ANTHROPIC_BASE_URL_WITH_PROXY_PORT,
            "ANTHROPIC_DISABLE_TELEMETRY": "1",
            "CLAUDE_SUPPRESS_FALLBACK": "1",
        },
        ("ANTHROPIC_MODEL",),
    ),
    (
        "claude",
        "local-model",
        {
            "ANTHROPIC_BASE_URL": ANTHROPIC_BASE_URL_WITH_PROXY_PORT,
            "ANTHROPIC_DISABLE_TELEMETRY": "1",
            "CLAUDE_SUPPRESS_FALLBACK": "1",
            "ANTHROPIC_MODEL": "local-model",
        },
        (),
    ),
    ("codex", None, {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT}, ("OPENAI_MODEL",)),
    (
        "codex",
        "local-model",
        {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT, "OPENAI_MODEL": "local-model"},
        (),
    ),
    ("opencode", None, {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT}, ("OPENAI_MODEL",)),
    (
        "opencode",
        "local-model",
        {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT, "OPENAI_MODEL": "local-model"},
        (),
    ),
    ("pi", None, {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT}, ("OPENAI_MODEL",)),
    (
        "pi",
        "local-model",
        {"OPENAI_BASE_URL": OPENAI_BASE_URL_WITH_PROXY_PORT, "OPENAI_MODEL": "local-model"},
        (),
    ),
)

HARNESS_ENDPOINT_VARS: tuple[str, ...] = ("ANTHROPIC_BASE_URL", "AGY_GATEWAY_URL", "OPENAI_BASE_URL")


@pytest.fixture(autouse=True)
def _clean_holon_and_agent_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in CLEARED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.mark.parametrize(("agent", "model", "expected_vars", "absent_vars"), LOCAL_LLM_ENV_MATRIX)
def test_build_agent_env_with_local_llm_base_sets_expected_harness_endpoint_vars(
    agent: str, model: str | None, expected_vars: dict[str, str], absent_vars: tuple[str, ...]
) -> None:
    env = build_agent_env(agent, 8080, model=model, local_llm_base="localhost:8081")
    for var, value in expected_vars.items():
        assert env[var] == value
    for var in absent_vars:
        assert var not in env


@pytest.mark.parametrize("agent", ("agy", "claude", "codex", "opencode", "pi"))
def test_build_agent_env_without_local_llm_base_leaves_harness_endpoint_vars_unset(agent: str) -> None:
    env = build_agent_env(agent, 8080, model="local-model")
    for var in HARNESS_ENDPOINT_VARS:
        assert var not in env


def test_agy_gateway_url_uses_non_loopback_nip_io_alias() -> None:
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    gateway = urlsplit(env["AGY_GATEWAY_URL"])
    assert gateway.hostname == "127.0.0.1.nip.io"
    assert gateway.hostname not in ("127.0.0.1", "localhost", "::1")
    assert gateway.hostname.endswith(".nip.io")
    assert gateway.port == 8080


LAUNCH_MATRIX: tuple[tuple[str, str | None, dict[str, str] | None], ...] = (
    ("agy", None, None),
    ("agy", "local-model", expected_route_env(model="local-model", server_path=LOCALHOST_8081_SERVER_PATH)),
    ("claude", "local-model", {"ANTHROPIC_BASE_URL": NAMED_ANTHROPIC_BASE_URL}),
    ("codex", "local-model", {"OPENAI_BASE_URL": NAMED_OPENAI_BASE_URL}),
    ("opencode", "local-model", {"OPENAI_BASE_URL": NAMED_OPENAI_BASE_URL}),
    ("pi", "local-model", {"OPENAI_BASE_URL": NAMED_OPENAI_BASE_URL}),
)


@pytest.mark.parametrize(("agent", "model", "expected_vars"), LAUNCH_MATRIX)
def test_run_agent_with_local_llm_base_launches_through_the_harness_route(
    agent: str,
    model: str | None,
    expected_vars: dict[str, str] | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var, value in (("HOME", tmp_path), ("CACHE_DIR", tmp_path / "cache"), ("WIRE_LOG_DIR", tmp_path / "logs")):
        monkeypatch.setenv(var, str(value))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
    binary = install_fake_agy(tmp_path, binary_name=agent)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.defpath}")
    execute = Recorder.returning(0)
    ensure = Recorder.returning(False)
    agents_module = "holon_coherence.commands.agents"
    monkeypatch.setattr(f"{agents_module}.ensure_proxy_running", ensure)
    monkeypatch.setattr(f"{agents_module}.probe_host_local_reachable", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{agents_module}.execute_interactive_process", execute)
    monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
    monkeypatch.setattr(f"{GATEWAY_MODULE}.endpoint_reachable_from_host", Recorder.returning(True))
    options: dict[str, Any] = {"port": 8080, "local_llm_base": "localhost:8081", "model": model}
    code = run_agent(agent, ["-p", "x"], **options)
    if expected_vars is None:
        assert code == 1
        assert ensure.calls == []
        assert execute.calls == []
        return
    assert code == 0
    ((command, env),) = [call[0] for call in execute.calls]
    gateway_args = ["--model", "local-model", "--no-server"] if agent == "agy" else []
    assert command == [str(binary), *gateway_args, "-p", "x"]
    if agent == "agy":
        closed_port = urlsplit(env["HTTP_PROXY"]).port
        assert closed_port not in (None, 8080, 8081)
        assert route_guarded_names(env) == expected_route_env(
            model="local-model", closed_port=closed_port, server_path=LOCALHOST_8081_SERVER_PATH
        )
        assert agy_calls(tmp_path) == ["--version"]
        return
    assert {var: env.get(var) for var in expected_vars} == expected_vars
