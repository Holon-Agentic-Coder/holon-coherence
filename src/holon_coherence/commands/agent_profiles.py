from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol

from holon_coherence.commands.address_display import displayable_address, split_user_address
from holon_coherence.host_local import is_loopback_host


class LocalLlmEnvApplier(Protocol):
    def __call__(
        self,
        env: dict[str, str],
        port: int | tuple[str, int],
        model: str | None,
        holon_key: str | None,
        server_path: str = "",
    ) -> None: ...


def _split_proxy_target(target: int | tuple[str, int]) -> tuple[str, int]:
    return target if isinstance(target, tuple) else ("127.0.0.1", target)


def _format_proxy_host(proxy_host: str) -> str:
    stripped = proxy_host.strip().strip("[]")
    return f"[{stripped}]" if ":" in stripped else stripped


def _apply_no_local_llm_env(
    env: dict[str, str],
    port: int | tuple[str, int],
    model: str | None,
    holon_key: str | None,
    server_path: str = "",
) -> None:
    pass


def _apply_anthropic_env(
    env: dict[str, str],
    port: int | tuple[str, int],
    model: str | None,
    holon_key: str | None,
    server_path: str = "",
) -> None:
    proxy_host, proxy_port = _split_proxy_target(port)
    env["ANTHROPIC_BASE_URL"] = f"http://{_format_proxy_host(proxy_host)}:{proxy_port}{server_path}"
    env["ANTHROPIC_AUTH_TOKEN"] = holon_key or "sk-ant-local"
    env["ANTHROPIC_API_KEY"] = holon_key or "sk-ant-local"
    if model:
        env["ANTHROPIC_MODEL"] = model
    env["ANTHROPIC_DISABLE_TELEMETRY"] = "1"
    env["CLAUDE_SUPPRESS_FALLBACK"] = "1"


def loopback_gateway_diagnostic(gateway_url: str) -> str | None:
    address = split_user_address(gateway_url)
    if address is None or not is_loopback_host(address.host):
        return None
    return (
        f"AGY_GATEWAY_URL {displayable_address(gateway_url)} uses a loopback address that bypasses the "
        "proxy, so the agent's traffic is never intercepted; unset AGY_GATEWAY_URL or "
        "point it at the non-loopback spelling http://127.0.0.1.nip.io:<port> that "
        "holon-coherence sets."
    )


def _apply_gemini_gateway_env(
    env: dict[str, str],
    port: int | tuple[str, int],
    model: str | None,
    holon_key: str | None,
    server_path: str = "",
) -> None:
    proxy_host, proxy_port = _split_proxy_target(port)
    existing_gateway = env.get("AGY_GATEWAY_URL")
    if existing_gateway:
        diagnostic = loopback_gateway_diagnostic(existing_gateway)
        if diagnostic:
            print(f"⚠️  {diagnostic}", file=sys.stderr)
    gateway_host = "127.0.0.1.nip.io" if is_loopback_host(proxy_host) else _format_proxy_host(proxy_host)
    env["AGY_GATEWAY_URL"] = f"http://{gateway_host}:{proxy_port}{server_path}"
    if model:
        env["AGY_MODEL"] = model
    env.setdefault("GEMINI_API_KEY", holon_key or "dummy-local-key")
    env.setdefault("AGY_USER_TOKEN", holon_key or "dummy-local-key")


def _apply_openai_compatible_env(
    env: dict[str, str],
    port: int | tuple[str, int],
    model: str | None,
    holon_key: str | None,
    server_path: str = "",
) -> None:
    proxy_host, proxy_port = _split_proxy_target(port)
    env["OPENAI_BASE_URL"] = f"http://{_format_proxy_host(proxy_host)}:{proxy_port}{server_path}/v1"
    env["OPENAI_API_KEY"] = holon_key or "sk-local"
    if model:
        env["OPENAI_MODEL"] = model


@dataclass(frozen=True)
class AgentProfile:
    name: str
    binaries: tuple[str, ...]
    apply_local_llm_env: LocalLlmEnvApplier = _apply_no_local_llm_env
    auth_key_env_vars: tuple[str, ...] = ()
    auth_key_keeps_existing: bool = False
    default_env_vars: tuple[tuple[str, str], ...] = ()
    proxy_translates_local_requests: bool = False
    # why: agy reads no AGY_GATEWAY_URL; its only local route needs gateway settings and launch arguments
    verifies_local_route: bool = True

    def apply_auth_key_env(self, env: dict[str, str], holon_key: str) -> None:
        for var in self.auth_key_env_vars:
            if self.auth_key_keeps_existing:
                env.setdefault(var, holon_key)
            else:
                env[var] = holon_key

    def apply_default_env(self, env: dict[str, str]) -> None:
        for key, value in self.default_env_vars:
            env.setdefault(key, value)

    def declared_local_model(self, model: str | None) -> str:
        if not self.proxy_translates_local_requests:
            return ""
        return model or ""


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
                    proxy_translates_local_requests=True,
                    verifies_local_route=False,
                ),
                AgentProfile(
                    name="claude",
                    binaries=("claude",),
                    apply_local_llm_env=_apply_anthropic_env,
                    auth_key_env_vars=("ANTHROPIC_API_KEY",),
                    auth_key_keeps_existing=True,
                    default_env_vars=(("CLAUDE_CODE_EXPERIMENTAL_CODE_MODE", "1"),),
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
