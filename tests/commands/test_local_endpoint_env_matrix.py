from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from holon_coherence.commands.agents import build_agent_env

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
)

AGY_GATEWAY_URL_WITH_PROXY_PORT = "http://127.0.0.1.nip.io:8080"
ANTHROPIC_BASE_URL_WITH_PROXY_PORT = "http://127.0.0.1:8080"
OPENAI_BASE_URL_WITH_PROXY_PORT = "http://127.0.0.1:8080/v1"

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
