from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections.abc import Callable
from typing import Any, NamedTuple, TypedDict, Unpack

from holon_coherence.commands.address_display import displayable_endpoint
from holon_coherence.commands.agent_flags import MAX_TCP_PORT, MIN_TCP_PORT
from holon_coherence.commands.agent_flags import extract_runner_flags as extract_runner_flags
from holon_coherence.commands.agent_profiles import AGENT_PROFILES, agent_profile
from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS as SUPPORTED_AGENTS
from holon_coherence.commands.agy_gateway_route import (
    MISSING_MODEL_REASON,
    AgyGatewayRoute,
    agy_gateway_refusal_message,
    plan_agy_gateway_route,
)
from holon_coherence.commands.agy_version_probe import AgyProbeContext, reserved_closed_loopback_port
from holon_coherence.commands.ca import CA_ENV_VARS
from holon_coherence.commands.docker_ops import stop_proxy_container
from holon_coherence.commands.gateway_bypass_warning import agy_gateway_bypass_warning
from holon_coherence.commands.local_llm_route import LocalLlmRoute, probe_host_local_reachable, report_local_llm_route
from holon_coherence.commands.runner import build_proxy_env, execute_interactive_process
from holon_coherence.commands.start import ensure_proxy_running, plan_local_llm_route
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings, parse_port

AGENT_BINARY_MAP: dict[str, list[str]] = {name: list(profile.binaries) for name, profile in AGENT_PROFILES.items()}


def resolve_agent_binary(agent_name: str) -> str | None:
    for candidate in agent_profile(agent_name).binaries:
        path = shutil.which(candidate)
        if path:
            return path
    return None


def _apply_proxy_and_ca_env(env: dict[str, str], port: int, drop_no_proxy: tuple[str, ...]) -> None:
    proxy_env = build_proxy_env(f"http://127.0.0.1:{port}", drop_no_proxy=drop_no_proxy)
    env.update(proxy_env)
    if not all(var in proxy_env for var in CA_ENV_VARS):
        for var in CA_ENV_VARS:
            env.pop(var, None)


class AgentEnvOptions(TypedDict, total=False):
    drop_no_proxy: tuple[str, ...]
    model: str | None
    local_llm_base: str | None
    server_path: str


def build_agent_env(agent_name: str, port: int, **options: Unpack[AgentEnvOptions]) -> dict[str, str]:
    env = os.environ.copy()
    _apply_proxy_and_ca_env(env, port, options.get("drop_no_proxy", ()))
    holon_key = env.get("HOLON_AGENT_KEY")
    profile = agent_profile(agent_name)
    profile.apply_default_env(env)
    if options.get("local_llm_base") or CoherenceSettings.from_env().local_llm_base:
        env.setdefault("USER", "holon")
        profile.apply_local_llm_env(env, port, options.get("model"), holon_key, options.get("server_path", ""))
    if holon_key:
        profile.apply_auth_key_env(env, holon_key)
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
    primary_bin = agent_profile(agent_name).binaries[0]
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
            f"Error: --local-llm-base '{displayable_endpoint(local_llm_base)}' is not a usable endpoint.\n"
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


class AgentLocalRouteSetup(NamedTuple):
    drop_no_proxy: tuple[str, ...]
    reachable: bool


def _setup_agent_local_route(route: LocalLlmRoute | None) -> AgentLocalRouteSetup:
    if route is None:
        return AgentLocalRouteSetup((), True)
    if route.target.port is None:
        print(
            "⚠️  --local-llm-base without a port skips the container reachability preflight; "
            "prefer localhost:8081 so the route can be verified before NO_PROXY is changed.",
            file=sys.stderr,
        )
        reachable, detail = True, "preflight skipped (no port given)"
    else:
        reachable, detail = probe_host_local_reachable(route.target.port)
    return AgentLocalRouteSetup(report_local_llm_route(route, reachable, detail), reachable)


def _execute_agent_with_cleanup(cmd: list[str], env: dict[str, str], teardown: bool) -> int:
    try:
        return execute_interactive_process(cmd, env)
    finally:
        if teardown:
            stop_proxy_container()


def _ensure_agent_proxy(agent_name: str, port: int, route: LocalLlmRoute | None, model: str | None) -> bool:
    if route is None:
        return ensure_proxy_running(port=port, host_local_spec="")
    return ensure_proxy_running(
        port=port,
        host_local_spec=route.container_env_value,
        local_model=agent_profile(agent_name).declared_local_model(model),
    )


def _refuse_unreachable_gateway_route(agent_name: str, route: LocalLlmRoute, teardown: bool) -> int:
    print(
        f"Error: the proxy container cannot reach the local endpoint {route.target.canonical}, so {agent_name} "
        "was not started and nothing was sent.",
        file=sys.stderr,
    )
    if teardown:
        stop_proxy_container()
    return 1


def _resolve_launchable_binary(agent_name: str, needs_gateway_route: bool, model: str | None) -> str | None:
    if needs_gateway_route and not model:
        print(agy_gateway_refusal_message(MISSING_MODEL_REASON), file=sys.stderr)
        return None
    binary_path = resolve_agent_binary(agent_name)
    if not binary_path:
        _report_missing_binary(agent_name)
    return binary_path


class AgentLaunch(NamedTuple):
    agent_name: str
    binary_path: str
    agent_args: list[str]
    port: int
    route: LocalLlmRoute | None
    model: str | None
    local_llm_base: str | None
    ephemeral: bool


def _launch_agent(launch: AgentLaunch, gateway: tuple[AgyGatewayRoute, int] | None) -> int:
    container_started = _ensure_agent_proxy(launch.agent_name, launch.port, launch.route, launch.model)
    teardown = launch.ephemeral and container_started
    local_route = _setup_agent_local_route(launch.route)
    if gateway is not None and launch.route is not None and not local_route.reachable:
        return _refuse_unreachable_gateway_route(launch.agent_name, launch.route, teardown)
    child_env = build_agent_env(
        launch.agent_name,
        launch.port,
        drop_no_proxy=local_route.drop_no_proxy,
        model=launch.model,
        local_llm_base=launch.local_llm_base,
        server_path=launch.route.server_path if launch.route else "",
    )
    agent_command = [launch.binary_path, *launch.agent_args]
    if gateway is not None:
        gateway_route, closed_port = gateway
        child_env = gateway_route.child_env(child_env, closed_port)
        agent_command = gateway_route.launch_command(launch.binary_path, launch.agent_args)
    return _execute_agent_with_cleanup(agent_command, child_env, teardown)


def _launch_agy_gateway_route(launch: AgentLaunch, route: LocalLlmRoute) -> int:
    with reserved_closed_loopback_port() as closed_port:
        gateway_route = plan_agy_gateway_route(
            agent_args=launch.agent_args,
            model=launch.model,
            port=launch.port,
            route=route,
            probe=AgyProbeContext(launch.binary_path, os.environ.copy(), closed_port),
        )
        if isinstance(gateway_route, str):
            print(gateway_route, file=sys.stderr)
            return 1
        return _launch_agent(launch, (gateway_route, closed_port))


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

    local_llm_base = _resolve_local_llm_base(options.get("local_llm_base"))
    model = options.get("model")
    needs_gateway_route = bool(local_llm_base) and not agent_profile(agent_name).verifies_local_route
    binary_path = _resolve_launchable_binary(agent_name, needs_gateway_route, model)
    if not binary_path:
        return 1
    if bypass_warning := agy_gateway_bypass_warning(agent_name, os.environ, port, local_llm_base):
        print(bypass_warning, file=sys.stderr)

    route_ok, route = _plan_agent_route(local_llm_base, port, plan_local_llm_route)
    if not route_ok:
        return 1
    launch = AgentLaunch(
        agent_name, binary_path, agent_args, port, route, model, local_llm_base, bool(options.get("ephemeral", False))
    )
    if route is not None and needs_gateway_route:
        return _launch_agy_gateway_route(launch, route)
    return _launch_agent(launch, None)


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


def _add_agent_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ephemeral", action="store_true", help="Stop proxy container after agent process exits")
    parser.add_argument(
        "--port", type=int, default=None, help=f"Proxy port (default: {DEFAULT_PROXY_PORT} or HOLON_PROXY_PORT)"
    )
    parser.add_argument(
        "--model",
        default=None,
        metavar="MODEL",
        help="Model identifier to configure for the agent",
    )
    parser.add_argument(
        "--local-llm-base",
        default=None,
        metavar="BASE",
        help="Host-local model server endpoint to intercept and reroute via the Docker host gateway",
    )
    parser.add_argument(
        "--local-llm-endpoint",
        default=None,
        metavar="ENDPOINT",
        help="Alias for --local-llm-base",
    )
    parser.add_argument("agent_args", nargs=argparse.REMAINDER, help="Arguments passed to the agent")
    parser.set_defaults(handler=handle)


def register(subparsers: Any) -> list[argparse.ArgumentParser]:
    run_agent_parser = subparsers.add_parser("run-agent", help="Run a coding agent with automated background proxy")
    run_agent_parser.add_argument("agent", choices=SUPPORTED_AGENTS, help="Target agent")
    _add_agent_run_arguments(run_agent_parser)
    parsers = [run_agent_parser]
    for agent_alias in SUPPORTED_AGENTS:
        alias_parser = subparsers.add_parser(
            agent_alias, help=f"Run {agent_alias} agent with automated background proxy"
        )
        _add_agent_run_arguments(alias_parser)
        parsers.append(alias_parser)
    return parsers
