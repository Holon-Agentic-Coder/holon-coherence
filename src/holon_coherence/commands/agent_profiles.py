from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

LocalLlmEnvApplier = Callable[[dict[str, str], int, str | None, str | None], None]


def _apply_no_local_llm_env(env: dict[str, str], port: int, model: str | None, holon_key: str | None) -> None:
    pass


def _apply_anthropic_env(env: dict[str, str], port: int, model: str | None, holon_key: str | None) -> None:
    env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{port}"
    env["ANTHROPIC_AUTH_TOKEN"] = holon_key or "sk-ant-local"
    env["ANTHROPIC_API_KEY"] = holon_key or "sk-ant-local"
    if model:
        env["ANTHROPIC_MODEL"] = model
    env["ANTHROPIC_DISABLE_TELEMETRY"] = "1"
    env["CLAUDE_SUPPRESS_FALLBACK"] = "1"


def _apply_gemini_gateway_env(env: dict[str, str], port: int, model: str | None, holon_key: str | None) -> None:
    env["AGY_GATEWAY_URL"] = f"http://127.0.0.1.nip.io:{port}"
    if model:
        env["AGY_MODEL"] = model
    env.setdefault("GEMINI_API_KEY", holon_key or "dummy-local-key")
    env.setdefault("AGY_USER_TOKEN", holon_key or "dummy-local-key")


def _apply_openai_compatible_env(env: dict[str, str], port: int, model: str | None, holon_key: str | None) -> None:
    env["OPENAI_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    if model:
        env["OPENAI_MODEL"] = model


@dataclass(frozen=True)
class AgentProfile:
    name: str
    binaries: tuple[str, ...]
    apply_local_llm_env: LocalLlmEnvApplier = _apply_no_local_llm_env
    auth_key_env_vars: tuple[str, ...] = ()
    auth_key_keeps_existing: bool = False

    def apply_auth_key_env(self, env: dict[str, str], holon_key: str) -> None:
        for var in self.auth_key_env_vars:
            if self.auth_key_keeps_existing:
                env.setdefault(var, holon_key)
            else:
                env[var] = holon_key


AGENT_PROFILES: Mapping[str, AgentProfile] = MappingProxyType(
    {
        profile.name: profile
        for profile in sorted(
            (
                AgentProfile(
                    name="agy",
                    binaries=("agy", "antigravity"),
                    apply_local_llm_env=_apply_gemini_gateway_env,
                    auth_key_env_vars=("GEMINI_API_KEY", "AGY_USER_TOKEN"),
                ),
                AgentProfile(
                    name="claude",
                    binaries=("claude",),
                    apply_local_llm_env=_apply_anthropic_env,
                    auth_key_env_vars=("ANTHROPIC_API_KEY",),
                    auth_key_keeps_existing=True,
                ),
                AgentProfile(
                    name="codex",
                    binaries=("codex", "chatgpt"),
                    apply_local_llm_env=_apply_openai_compatible_env,
                    auth_key_env_vars=("OPENAI_API_KEY",),
                ),
                AgentProfile(
                    name="opencode",
                    binaries=("opencode",),
                    apply_local_llm_env=_apply_openai_compatible_env,
                    auth_key_env_vars=("OPENCODE_API_KEY",),
                ),
                AgentProfile(
                    name="pi",
                    binaries=("pi",),
                    apply_local_llm_env=_apply_openai_compatible_env,
                    auth_key_env_vars=("PI_API_KEY",),
                ),
            ),
            key=lambda profile: profile.name,
        )
    }
)
SUPPORTED_AGENTS: tuple[str, ...] = tuple(AGENT_PROFILES)


def agent_profile(name: str) -> AgentProfile:
    return AGENT_PROFILES.get(name) or AgentProfile(name=name, binaries=(name,))
