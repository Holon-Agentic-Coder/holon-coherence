from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections.abc import Callable
from typing import Any, TypedDict, Unpack

from holon_coherence.commands.agent_flags import MAX_TCP_PORT, MIN_TCP_PORT
from holon_coherence.commands.agent_flags import RunnerFlags as RunnerFlags
from holon_coherence.commands.agent_flags import extract_runner_flags as extract_runner_flags
from holon_coherence.commands.agent_help import SUPPORTED_AGENTS
from holon_coherence.commands.agent_help import _print_agent_help as _print_agent_help
from holon_coherence.commands.agent_help import _print_run_agent_help as _print_run_agent_help
from holon_coherence.commands.ca import CA_ENV_VARS
from holon_coherence.commands.docker_ops import stop_proxy_container
from holon_coherence.commands.runner import build_proxy_env, execute_interactive_process
from holon_coherence.commands.start import (
    DEFAULT_PROXY_PORT,
    LocalLlmRoute,
    ensure_proxy_running,
    plan_local_llm_route,
    probe_host_local_reachable,
    report_local_llm_route,
)
from holon_coherence.settings import CoherenceSettings, parse_port

AGENT_BINARY_MAP: dict[str, list[str]] = {
    "agy": ["agy", "antigravity"],
    "claude": ["claude"],
    "codex": ["codex", "chatgpt"],
    "opencode": ["opencode"],
    "pi": ["pi"],
}


def resolve_agent_binary(agent_name: str) -> str | None:
    candidates = AGENT_BINARY_MAP.get(agent_name, [agent_name])
    for candidate in candidates:
        path = shutil.which(candidate)
        if path:
            return path
    return None


_AGENT_KEY_ENV_VARS: dict[str, tuple[str, ...]] = {
    "agy": ("GEMINI_API_KEY", "AGY_USER_TOKEN"),
    "codex": ("OPENAI_API_KEY",),
    "opencode": ("OPENCODE_API_KEY",),
    "pi": ("PI_API_KEY",),
}


def _apply_proxy_and_ca_env(env: dict[str, str], port: int, drop_no_proxy: tuple[str, ...]) -> None:
    proxy_env = build_proxy_env(f"http://127.0.0.1:{port}", drop_no_proxy=drop_no_proxy)
    env.update(proxy_env)
    if not all(var in proxy_env for var in CA_ENV_VARS):
        for var in CA_ENV_VARS:
            env.pop(var, None)


def _apply_local_llm_env(
    env: dict[str, str], agent_name: str, port: int, model: str | None, holon_key: str | None
) -> None:
    env.setdefault("USER", "holon")
    if agent_name == "claude":
        env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{port}"
        env["ANTHROPIC_AUTH_TOKEN"] = holon_key or "sk-ant-local"
        env["ANTHROPIC_API_KEY"] = holon_key or "sk-ant-local"
        if model:
            env["ANTHROPIC_MODEL"] = model
        env["ANTHROPIC_DISABLE_TELEMETRY"] = "1"
        env["CLAUDE_SUPPRESS_FALLBACK"] = "1"
    elif agent_name == "agy":
        env["AGY_GATEWAY_URL"] = f"http://127.0.0.1.nip.io:{port}"
        if model:
            env["AGY_MODEL"] = model
        env.setdefault("GEMINI_API_KEY", holon_key or "dummy-local-key")
        env.setdefault("AGY_USER_TOKEN", holon_key or "dummy-local-key")
    elif agent_name in ("codex", "opencode", "pi"):
        env["OPENAI_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
        if model:
            env["OPENAI_MODEL"] = model


def _apply_auth_key_env(env: dict[str, str], agent_name: str, holon_key: str) -> None:
    if agent_name == "claude":
        env.setdefault("ANTHROPIC_API_KEY", holon_key)
        return
    for var in _AGENT_KEY_ENV_VARS.get(agent_name, ()):
        env[var] = holon_key


def build_agent_env(
    agent_name: str,
    port: int,
    drop_no_proxy: tuple[str, ...] = (),
    model: str | None = None,
    local_llm_base: str | None = None,
) -> dict[str, str]:
    env = os.environ.copy()
    _apply_proxy_and_ca_env(env, port, drop_no_proxy)
    holon_key = env.get("HOLON_AGENT_KEY")
    if local_llm_base or CoherenceSettings.from_env().local_llm_base:
        _apply_local_llm_env(env, agent_name, port, model, holon_key)
    if holon_key:
        _apply_auth_key_env(env, agent_name, holon_key)
    return env


class AgentRunOptions(TypedDict, total=False):
    ephemeral: bool
    port: int | None
    local_llm_base: str | None
    model: str | None


def _resolve_agent_port(port: int | None) -> int | None:
    if port is not None:
        if not (MIN_TCP_PORT <= port <= MAX_TCP_PORT):
            print(f"Error: Port must be between {MIN_TCP_PORT} and {MAX_TCP_PORT}, got {port}.", file=sys.stderr)
            return None
        return port
    settings = CoherenceSettings.from_env()
    if settings.proxy_port_raw and parse_port(settings.proxy_port_raw, 0) == 0:
        print(
            f"⚠️  Invalid HOLON_PROXY_PORT '{settings.proxy_port_raw}', falling back to {settings.proxy_port}.",
            file=sys.stderr,
        )
    return settings.proxy_port


def _report_missing_binary(agent_name: str) -> None:
    primary_bin = AGENT_BINARY_MAP.get(agent_name, [agent_name])[0]
    print(
        f"Error: Agent CLI binary '{primary_bin}' not found on PATH.\n"
        f"Please install '{primary_bin}' and ensure it is accessible in your PATH.",
        file=sys.stderr,
    )


def _resolve_local_llm_base(local_llm_base: str | None) -> str | None:
    if local_llm_base is not None:
        return local_llm_base
    return CoherenceSettings.from_env().local_llm_base


def _plan_agent_route(
    local_llm_base: str | None, port: int, plan_route: Callable[[str], LocalLlmRoute | None]
) -> tuple[bool, LocalLlmRoute | None]:
    if local_llm_base is None:
        return True, None
    route = plan_route(local_llm_base)
    if route is None:
        print(
            f"Error: --local-llm-base '{local_llm_base}' is not a usable endpoint.\n"
            "Expected host:port or a base URL, e.g. localhost:8081, 127.0.0.1:8081, "
            "192.168.2.13:8081, http://localhost:11434/v1.",
            file=sys.stderr,
        )
        return False, None
    if route.target.port == port:
        print(
            f"Error: --local-llm-base port ({route.target.port}) cannot be the same as proxy port ({port}).",
            file=sys.stderr,
        )
        return False, None
    return True, route


def _setup_agent_local_route(route: LocalLlmRoute | None) -> tuple[str, ...]:
    if route is None:
        return ()
    if route.target.port is None:
        print(
            "⚠️  --local-llm-base without a port skips the container reachability preflight; "
            "prefer localhost:8081 so the route can be verified before NO_PROXY is changed.",
            file=sys.stderr,
        )
        reachable, detail = True, "preflight skipped (no port given)"
    else:
        reachable, detail = probe_host_local_reachable(route.target.port)
    return report_local_llm_route(route, reachable, detail)


def _execute_agent_with_cleanup(cmd: list[str], env: dict[str, str], teardown: bool) -> int:
    try:
        return execute_interactive_process(cmd, env)
    finally:
        if teardown:
            stop_proxy_container()


def run_agent(
    agent_name: str,
    agent_args: list[str],
    **options: Unpack[AgentRunOptions],
) -> int:
    unknown = sorted(set(options) - AgentRunOptions.__optional_keys__ - AgentRunOptions.__required_keys__)
    if unknown:
        raise TypeError(f"run_agent() got unexpected keyword argument(s): {', '.join(unknown)}")
    port = _resolve_agent_port(options.get("port"))
    if port is None:
        return 1

    binary_path = resolve_agent_binary(agent_name)
    if not binary_path:
        _report_missing_binary(agent_name)
        return 1

    local_llm_base = _resolve_local_llm_base(options.get("local_llm_base"))
    route_ok, route = _plan_agent_route(local_llm_base, port, plan_local_llm_route)
    if not route_ok:
        return 1

    container_started = ensure_proxy_running(port=port, host_local_spec=route.container_env_value if route else "")
    drop_no_proxy = _setup_agent_local_route(route)
    child_env = build_agent_env(
        agent_name,
        port,
        drop_no_proxy=drop_no_proxy,
        model=options.get("model"),
        local_llm_base=local_llm_base,
    )
    teardown = bool(options.get("ephemeral", False) and container_started)
    return _execute_agent_with_cleanup([binary_path, *agent_args], child_env, teardown)


def handle(args: Any) -> int:
    cmd = getattr(args, "command", None)
    agent_name = getattr(args, "agent", None) if cmd == "run-agent" else cmd
    if not agent_name:
        return 1
    local_llm_base = getattr(args, "local_llm_base", None) or getattr(args, "local_llm_endpoint", None)
    return run_agent(
        agent_name,
        getattr(args, "agent_args", []),
        ephemeral=getattr(args, "ephemeral", False),
        port=getattr(args, "port", None),
        local_llm_base=local_llm_base,
        model=getattr(args, "model", None),
    )


def register(subparsers: Any) -> list[argparse.ArgumentParser]:
    run_agent_parser = subparsers.add_parser("run-agent", help="Run a coding agent with automated background proxy")
    run_agent_parser.add_argument("agent", choices=sorted(set(SUPPORTED_AGENTS)), help="Target agent")
    run_agent_parser.add_argument(
        "--ephemeral", action="store_true", help="Stop proxy container after agent process exits"
    )
    run_agent_parser.add_argument(
        "--port", type=int, default=None, help=f"Proxy port (default: {DEFAULT_PROXY_PORT} or HOLON_PROXY_PORT)"
    )
    run_agent_parser.add_argument(
        "--model",
        default=None,
        metavar="MODEL",
        help="Model identifier to configure for the agent",
    )
    run_agent_parser.add_argument(
        "--local-llm-base",
        default=None,
        metavar="BASE",
        help="Host-local model server endpoint to intercept and reroute via the Docker host gateway",
    )
    run_agent_parser.add_argument(
        "--local-llm-endpoint",
        default=None,
        metavar="ENDPOINT",
        help="Alias for --local-llm-base",
    )
    run_agent_parser.add_argument("agent_args", nargs=argparse.REMAINDER, help="Arguments passed to the agent")
    run_agent_parser.set_defaults(handler=handle)

    parsers = [run_agent_parser]
    for agent_alias in sorted(set(SUPPORTED_AGENTS)):
        alias_parser = subparsers.add_parser(
            agent_alias,
            help=f"Run {agent_alias} agent with automated background proxy",
        )
        alias_parser.add_argument(
            "--ephemeral", action="store_true", help="Stop proxy container after agent process exits"
        )
        alias_parser.add_argument(
            "--port", type=int, default=None, help=f"Proxy port (default: {DEFAULT_PROXY_PORT} or HOLON_PROXY_PORT)"
        )
        alias_parser.add_argument(
            "--model",
            default=None,
            metavar="MODEL",
            help="Model identifier to configure for the agent",
        )
        alias_parser.add_argument(
            "--local-llm-base",
            default=None,
            metavar="BASE",
            help="Host-local model server endpoint to intercept and reroute via the Docker host gateway",
        )
        alias_parser.add_argument(
            "--local-llm-endpoint",
            default=None,
            metavar="ENDPOINT",
            help="Alias for --local-llm-base",
        )
        alias_parser.add_argument("agent_args", nargs=argparse.REMAINDER, help="Arguments passed to the agent")
        alias_parser.set_defaults(handler=handle)
        parsers.append(alias_parser)

    return parsers
