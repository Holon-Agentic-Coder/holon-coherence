from __future__ import annotations

import argparse
import socket
import sys
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.address_display import reads_ambiguously, unusable_endpoint_error
from holon_coherence.commands.dropped_server_notice import (
    RunningServerDeclaration,
    announce_dropped_servers,
    read_running_server_declaration,
)
from holon_coherence.commands.endpoints import ExposedEndpoints, print_endpoints, token_recovery_command
from holon_coherence.commands.local_llm_route import (
    LocalLlmRoute,
)
from holon_coherence.commands.local_server_handshake import require_local_server_names
from holon_coherence.commands.runner import merge_no_proxy_values
from holon_coherence.commands.web_token import resolve_web_password, save_web_token
from holon_coherence.container.docker_probe import (
    container_host_local_spec,
    get_container_name,
    host_local_covered,
    is_port_in_use,
)
from holon_coherence.container.docker_probe import (
    container_host_local_spec as _docker_container_host_local_spec,
)
from holon_coherence.container.docker_run_args import DEFAULT_IMAGE, DEFAULT_WEB_PORT, ProxyLifecycleConfig
from holon_coherence.container.lifecycle import (
    PROXY_READY_TIMEOUT_SECONDS,
    ProxyLifecycle,
    find_available_port,
    is_in_container,
    require_docker_daemon,
)
from holon_coherence.host_local import (
    GATEWAY_HOSTNAME,
    LocalTarget,
    decode_declared_servers,
    detect_host_addresses,
    encode_declared_servers,
    expand_equivalence_class,
    normalize_host,
    parse_local_target,
    plan_no_proxy_pruning,
)
from holon_coherence.local_server_groups import declare_servers_of_this_machine, join_declared_specs
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings

TRUTHY_WEB_ENV_VALUES = ("1", "true", "yes", "on")

__all__ = [
    "TRUTHY_WEB_ENV_VALUES",
    "WEB_INSPECTOR_ENV_VAR",
    "ensure_proxy_running",
    "handle",
    "handle_start",
    "is_web_inspector_enabled",
    "plan_local_llm_route",
    "register",
    "wait_for_proxy_ready",
]

WEB_INSPECTOR_ENV_VAR = "HOLON_COHERENCE_WEB"


def is_web_inspector_enabled(args: Any, in_container: bool) -> bool:
    flag = getattr(args, "web", None)
    password_given = getattr(args, "web_password", None) is not None
    if flag is not None:
        if not flag and password_given:
            print(
                "⚠️  --web-password is ignored because --no-web disables the mitmweb inspector.",
                file=sys.stderr,
            )
        return bool(flag)
    if password_given:
        return True
    if in_container:
        return False
    return CoherenceSettings.from_env().web_inspector


def plan_local_llm_route(
    raw_base: str,
    *,
    merge_no_proxy_fn: Callable[[dict[str, str] | None], str] | None = None,
    detect_addrs_fn: Callable[[], tuple[str, ...]] | None = None,
    host_name_fn: Callable[[], str] | None = None,
) -> LocalLlmRoute | None:
    merge_no_proxy = merge_no_proxy_fn or merge_no_proxy_values
    detect_addrs = detect_addrs_fn or detect_host_addresses
    target = parse_local_target(raw_base)
    if target is None or reads_ambiguously(raw_base):
        return None
    host_addresses = detect_addrs()
    targets = (target, *(t for t in expand_equivalence_class(target, host_addresses) if t != target))
    # why: the gateway spelling tells the proxy a host address is this machine, which a lone address cannot show
    host_name = normalize_host((host_name_fn or socket.gethostname)())
    names_this_machine = target.host in host_addresses or target.host == host_name
    on_this_machine = (LocalTarget(GATEWAY_HOSTNAME, target.port),) if names_this_machine else ()
    return LocalLlmRoute(
        target=target,
        targets=targets,
        container_env_value=encode_declared_servers(((*targets, *on_this_machine),)),
        host_addresses=host_addresses,
        no_proxy_plan=plan_no_proxy_pruning(merge_no_proxy(None), target, host_addresses),
    )


def wait_for_proxy_ready(
    port: int, timeout: float = PROXY_READY_TIMEOUT_SECONDS, container_name: str | None = None
) -> bool:
    config = ProxyLifecycleConfig(port=port, container_name=container_name)
    return ProxyLifecycle(config).wait_until_ready(timeout_seconds=timeout)


def ensure_proxy_running(
    port: int = DEFAULT_PROXY_PORT,
    image: str = DEFAULT_IMAGE,
    host_local_spec: str = "",
    container_name: str | None = None,
    local_model: str | None = None,
) -> bool:
    config = ProxyLifecycleConfig(
        port=port,
        image=image,
        host_local_spec=host_local_spec,
        local_model=local_model,
        container_name=container_name,
        world_accessible_mounts=False,
    )
    lifecycle = ProxyLifecycle(config)
    container_started = lifecycle.start()
    if host_local_spec:
        proxy_action = "started" if container_started else lifecycle.last_action
        require_local_server_names(port, action=proxy_action)
    return container_started


def _resolve_start_local_llm(args: Any, initial_spec: str) -> tuple[str, LocalLlmRoute | None]:
    raw_base = getattr(args, "local_llm_base", None)
    if not raw_base:
        return initial_spec, None
    route = plan_local_llm_route(raw_base)
    if route is None:
        raise CommandExit(1, unusable_endpoint_error(raw_base))
    if route.target.port == args.port:
        raise CommandExit(
            1,
            f"Error: --local-llm-base port ({route.target.port}) cannot be the same as proxy port ({args.port}).",
        )
    inherited = decode_declared_servers(initial_spec, route.host_addresses)
    return encode_declared_servers((*inherited, *decode_declared_servers(route.container_env_value))), route


def _in_container_inspector_banner(web_port: int) -> str:
    return (
        f"🌐 mitmweb inspector listening on container port {web_port} (token hidden; run "
        "'holon-coherence web-token --name <container>' on the host for the full URL, or recover the "
        f"token with: {token_recovery_command('<container>')})"
    )


def _serve_in_container(args: Any, host_local_spec: str) -> None:
    web_port: int | None = None
    web_password: str | None = None
    if is_web_inspector_enabled(args, in_container=True):
        web_port = getattr(args, "web_port", DEFAULT_WEB_PORT)
        web_password = resolve_web_password(getattr(args, "web_password", None))
        save_web_token(web_password)
    config = ProxyLifecycleConfig(
        port=args.port, web_port=web_port, web_password=web_password, host_local_spec=host_local_spec
    )
    banner = _in_container_inspector_banner(web_port) if web_port is not None else None
    ProxyLifecycle(config).serve_in_container(banner=banner)


def _resolve_start_proxy_port(requested_port: int) -> int:
    if not is_port_in_use(requested_port):
        return requested_port
    actual_port = find_available_port(requested_port + 1)
    print(f"⚠️  Port {requested_port} is already in use on host. Mapping proxy to host port {actual_port} instead.")
    return actual_port


def _resolve_start_web_port(requested_port: int, reserved_ports: set[int]) -> int:
    actual_port = requested_port
    if actual_port in reserved_ports or is_port_in_use(actual_port):
        actual_port = find_available_port(actual_port + 1)
        while actual_port in reserved_ports or is_port_in_use(actual_port):
            actual_port = find_available_port(actual_port + 1)
        print(
            f"⚠️  Port {requested_port} is unavailable on host (in use, or taken by the proxy or the "
            f"local LLM endpoint). Mapping mitmweb inspector to host port {actual_port} instead."
        )
    return actual_port


def _resolve_start_web_inspector(
    args: Any, proxy_port: int, route: LocalLlmRoute | None
) -> tuple[int | None, str | None]:
    if not is_web_inspector_enabled(args, in_container=False):
        return None, None
    web_password = resolve_web_password(getattr(args, "web_password", None))
    save_web_token(web_password)
    reserved_ports = {proxy_port}
    if route is not None and route.target.port is not None:
        reserved_ports.add(route.target.port)
    return _resolve_start_web_port(getattr(args, "web_port", DEFAULT_WEB_PORT), reserved_ports), web_password


def _dispatch_proxy_lifecycle(lifecycle: ProxyLifecycle) -> None:
    config = lifecycle.config
    print(f"🐳 Starting holon-coherence proxy via Docker container on port {config.port}...")
    print_endpoints(ExposedEndpoints(proxy_port=config.port, web_port=config.web_port, web_token=config.web_password))
    lifecycle.launch()


def _read_running_declaration(container_name: str) -> RunningServerDeclaration:
    # why: tests that patch container_host_local_spec expect it to supply the running spec directly
    if container_host_local_spec is not _docker_container_host_local_spec:
        spec = container_host_local_spec(container_name)
        return RunningServerDeclaration(running=bool(spec), spec=spec)
    return read_running_server_declaration(container_name)


def _reconcile_running_servers(container_name: str, declared_spec: str, *, keep_on_busy_port: bool) -> str:
    declaration = _read_running_declaration(container_name)
    if not declaration.running:
        return declared_spec
    if declaration.spec is None:
        announce_dropped_servers(declaration, declared_spec)
        return declared_spec
    if host_local_covered(declaration.spec, declared_spec):
        return declared_spec
    if not keep_on_busy_port:
        announce_dropped_servers(declaration, declared_spec)
        return declared_spec
    kept = ", ".join(group[0].canonical for group in decode_declared_servers(declaration.spec))
    print(
        f"♻️  Keeping the local server(s) declared by the running proxy: {kept}. "
        "Stop it first with `holon-coherence stop` to drop them."
    )
    joined_spec = join_declared_specs(declaration.spec, declared_spec, detect_host_addresses)
    announce_dropped_servers(declaration, joined_spec)
    return joined_spec


def _start_on_host(args: Any, route: LocalLlmRoute | None, host_local_spec: str) -> None:
    require_docker_daemon()
    container_name = getattr(args, "name", None) or get_container_name()
    port = _resolve_start_proxy_port(args.port)
    # why: prepare() removes any running container with this name regardless of whether the requested port is busy
    host_local_spec = _reconcile_running_servers(
        container_name, host_local_spec, keep_on_busy_port=port != args.port and bool(host_local_spec)
    )
    config = ProxyLifecycleConfig(
        port=port,
        container_name=container_name,
        image=args.image,
        host_local_spec=host_local_spec,
        passive=getattr(args, "passive", False),
        detach=args.detach,
        rebuild=args.build,
    )
    ProxyLifecycle(config).prepare()
    web_port, web_password = _resolve_start_web_inspector(args, config.port, route)
    _dispatch_proxy_lifecycle(ProxyLifecycle(replace(config, web_port=web_port, web_password=web_password)))


def handle_start(args: Any) -> None:
    initial_spec = CoherenceSettings.from_env().host_local_hosts or ""
    in_container = is_in_container()
    if not in_container:
        initial_spec = declare_servers_of_this_machine(initial_spec, detect_host_addresses)
    host_local_spec, route = _resolve_start_local_llm(args, initial_spec)
    if in_container:
        _serve_in_container(args, host_local_spec)
        return
    _start_on_host(args, route, host_local_spec)


def handle(args: Any) -> int:
    handle_start(args)
    return 0


def register(subparsers: Any) -> argparse.ArgumentParser:
    start_parser: argparse.ArgumentParser = subparsers.add_parser(
        "start", help="Start the optimization proxy sidecar (via Docker by default)"
    )
    settings = CoherenceSettings.from_env()
    start_parser.add_argument(
        "--port",
        type=int,
        default=settings.proxy_port,
        help=f"Proxy listen port (default: {DEFAULT_PROXY_PORT} or HOLON_PROXY_PORT)",
    )
    start_parser.add_argument(
        "--local-llm-base",
        default=settings.local_llm_base,
        help=f"Host-local model server (e.g. localhost:8081) to intercept and route via {GATEWAY_HOSTNAME}",
    )
    start_parser.add_argument(
        "--web",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Launch the mitmweb raw request/response inspector (default: off, or on when HOLON_COHERENCE_WEB=1; "
        "mitmweb keeps every flow in memory, so leave it off for long-running proxies)",
    )
    start_parser.add_argument(
        "--web-port",
        type=int,
        default=DEFAULT_WEB_PORT,
        help=f"mitmweb inspector host port (default: {DEFAULT_WEB_PORT}; falls back to the next free port if occupied)",
    )
    start_parser.add_argument(
        "--web-password",
        default=None,
        help="Token protecting the mitmweb inspector (defaults to HOLON_COHERENCE_WEB_PASSWORD or an "
        "auto-generated token); implies --web unless --no-web is given",
    )
    start_parser.add_argument("-d", "--detach", action="store_true", help="Run Docker container in background")
    start_parser.add_argument(
        "--name",
        default=None,
        help="Container name (defaults to HOLON_CONTAINER_NAME or holon-coherence-proxy)",
    )
    start_parser.add_argument("--image", default=DEFAULT_IMAGE, help=f"Docker image tag (default: {DEFAULT_IMAGE})")
    start_parser.add_argument(
        "--passive",
        action="store_true",
        help="Run proxy in passive monitoring mode (baseline/logging only, no active optimization)",
    )
    start_parser.add_argument("--build", action="store_true", help="Rebuild Docker image before starting")
    start_parser.set_defaults(handler=handle)
    return start_parser
