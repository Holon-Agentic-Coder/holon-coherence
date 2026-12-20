from __future__ import annotations

import pytest

from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS, AgentProfile
from holon_coherence.commands.agents import build_agent_env

_CODE_MODE_VAR = "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE"
_NON_CLAUDE_AGENTS = [name for name in SUPPORTED_AGENTS if name != "claude"] + ["unknown-agent"]


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for var in (_CODE_MODE_VAR, "HOLON_AGENT_KEY", "HOLON_LOCAL_LLM_BASE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("holon_coherence.commands.agents.build_proxy_env", lambda *args, **kwargs: {})
    return monkeypatch


def test_claude_defaults_code_mode_to_one(isolated_env: pytest.MonkeyPatch) -> None:
    env = build_agent_env("claude", 8080)
    assert env[_CODE_MODE_VAR] == "1"


def test_claude_local_llm_defaults_code_mode_to_one(isolated_env: pytest.MonkeyPatch) -> None:
    env = build_agent_env("claude", 8080, local_llm_base="localhost:8081")
    assert env[_CODE_MODE_VAR] == "1"


@pytest.mark.parametrize("caller_value", ["0", "", "custom"])
def test_claude_preserves_caller_override(caller_value: str, isolated_env: pytest.MonkeyPatch) -> None:
    isolated_env.setenv(_CODE_MODE_VAR, caller_value)
    env = build_agent_env("claude", 8080)
    assert env[_CODE_MODE_VAR] == caller_value


@pytest.mark.parametrize("agent_name", _NON_CLAUDE_AGENTS)
def test_other_profiles_do_not_set_code_mode_by_default(agent_name: str, isolated_env: pytest.MonkeyPatch) -> None:
    env = build_agent_env(agent_name, 8080)
    assert _CODE_MODE_VAR not in env


@pytest.mark.parametrize("agent_name", _NON_CLAUDE_AGENTS)
def test_other_profiles_preserve_caller_code_mode(agent_name: str, isolated_env: pytest.MonkeyPatch) -> None:
    isolated_env.setenv(_CODE_MODE_VAR, "1")
    env = build_agent_env(agent_name, 8080)
    assert env[_CODE_MODE_VAR] == "1"


def test_apply_default_env_sets_missing_and_preserves_existing() -> None:
    profile = AgentProfile(
        name="custom",
        binaries=("custom",),
        default_env_vars=(("FOO", "1"), ("BAR", "2")),
    )
    env = {"FOO": "0"}
    profile.apply_default_env(env)
    assert env == {"FOO": "0", "BAR": "2"}
