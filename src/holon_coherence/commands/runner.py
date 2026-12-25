from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from holon_coherence.ca_generator import HOLON_ROOT_CA_CERT_FILENAME, MITMPROXY_CA_CERT_FILENAME
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.address_display import refuse_endpoint_flags
from holon_coherence.commands.ca import CA_ENV_VARS, get_or_create_merged_ca_bundle
from holon_coherence.commands.gateway_bypass_warning import agy_gateway_bypass_warning
from holon_coherence.commands.local_server_handshake import (
    name_local_server,
    proxy_origin_and_host,
    require_local_server_names,
)
from holon_coherence.commands.local_session_refusal import unnameable_local_endpoint_refusal
from holon_coherence.commands.process_signals import forwarded_signals, install_handlers, real_fd, restore_handlers
from holon_coherence.commands.unverified_route import unverified_local_route_refusal
from holon_coherence.host_local import parse_no_proxy
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings

NO_PROXY_HOSTS = "localhost,127.0.0.1,::1,169.254.169.254,api.github.com,github.com"


def merge_no_proxy_values(env: dict[str, str] | None = None) -> str:
    settings = CoherenceSettings.from_env(env)
    entries: list[str] = [entry.strip() for entry in NO_PROXY_HOSTS.split(",") if entry.strip()]
    for value in (settings.no_proxy, settings.no_proxy_lower):
        if value:
            entries.extend(entry.strip() for entry in value.split(",") if entry.strip())
    return ",".join(dict.fromkeys(entries))


def _resolve_ca_certificate_path(ca_cert_path: str | None) -> str:
    if ca_cert_path is None:
        env_ca = CoherenceSettings.from_env().ca_cert
        if env_ca is not None and os.path.exists(str(env_ca)):
            return str(env_ca)
        ca_cert = os.path.expanduser(os.path.join("~/.holon/proxy-ca", MITMPROXY_CA_CERT_FILENAME))
        if not os.path.exists(ca_cert):
            alt_ca = os.path.expanduser(os.path.join("~/.holon/certs", HOLON_ROOT_CA_CERT_FILENAME))
            if os.path.exists(alt_ca):
                return alt_ca
        return ca_cert

    ca_cert = os.path.expanduser(ca_cert_path)
    if not os.path.exists(ca_cert):
        alt_ca = os.path.join(os.path.dirname(ca_cert), HOLON_ROOT_CA_CERT_FILENAME)
        if os.path.exists(alt_ca):
            return alt_ca
    return ca_cert


def build_proxy_env(
    proxy_url: str,
    ca_cert_path: str | None = None,
    drop_no_proxy: tuple[str, ...] = (),
    *,
    merge_no_proxy_fn: Callable[[dict[str, str] | None], str] | None = None,
    bundle_getter_fn: Callable[[str], str] | None = None,
) -> dict[str, str]:
    merge_no_proxy = merge_no_proxy_fn or merge_no_proxy_values
    bundle_getter = bundle_getter_fn or get_or_create_merged_ca_bundle
    env: dict[str, str] = {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "ALL_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
        "all_proxy": proxy_url,
    }

    merged_no_proxy = merge_no_proxy(None)
    if drop_no_proxy:
        dropped = {entry.strip().lower() for entry in drop_no_proxy if entry.strip()}
        merged_no_proxy = ",".join(entry for entry in parse_no_proxy(merged_no_proxy) if entry.lower() not in dropped)
    env["NO_PROXY"] = merged_no_proxy
    env["no_proxy"] = merged_no_proxy
    settings = CoherenceSettings.from_env()
    env["COHERENCE_TOKEN_REDUCTION"] = "1" if settings.token_reduction else "0"
    env["HOLON_PASSIVE_MONITORING"] = "1" if settings.passive_monitoring else "0"

    ca_cert = _resolve_ca_certificate_path(ca_cert_path)
    if os.path.exists(ca_cert):
        merged_bundle = bundle_getter(ca_cert)
        for var in CA_ENV_VARS:
            env[var] = merged_bundle
    else:
        print(
            f"⚠️  Warning: CA certificate not found at '{ca_cert}'.\n"
            "Outbound TLS requests through the proxy may fail verification.\n"
            "Ensure 'holon-coherence start' has been run at least once or "
            "initialize CA with 'holon-coherence init-ca'.",
            file=sys.stderr,
        )

    return env


def execute_interactive_process(cmd: list[str], env: dict[str, str]) -> int:
    stdin_fd = real_fd(sys.stdin, subprocess.PIPE)
    stdout_fd = real_fd(sys.stdout, subprocess.PIPE)
    stderr_fd = real_fd(sys.stderr, subprocess.PIPE)

    try:
        proc = subprocess.Popen(cmd, env=env, stdin=stdin_fd, stdout=stdout_fd, stderr=stderr_fd)
    except OSError as err:
        print(f"Error: Failed to execute '{cmd[0]}': {err}", file=sys.stderr)
        return 126

    def _forward_signal(sig: int, frame: Any) -> None:
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError, ValueError, OSError):
                proc.send_signal(sig)

    forward_signals, old_handlers = forwarded_signals(sys.stdin)
    install_handlers(forward_signals, _forward_signal, old_handlers)

    try:
        while proc.poll() is None:
            with contextlib.suppress(KeyboardInterrupt):
                proc.wait()
    finally:
        restore_handlers(old_handlers)

    returncode: int | None = proc.returncode
    if returncode is not None and returncode < 0:
        return 128 + abs(returncode)
    return returncode if returncode is not None else 0


def handle_run(
    args: Any,
    *,
    env_builder_fn: Callable[..., dict[str, str]] | None = None,
    exec_proc_fn: Callable[[list[str], dict[str, str]], int] | None = None,
) -> int:
    env_builder = env_builder_fn or build_proxy_env
    exec_proc = exec_proc_fn or execute_interactive_process
    if not args.cmd:
        raise CommandExit(1, "Error: No command specified to run.")
    raw_cmd = args.cmd
    while raw_cmd[:1] == ["--"]:
        raw_cmd = raw_cmd[1:]
    if not raw_cmd:
        raise CommandExit(1, "Error: No command specified after '--'.")
    settings = CoherenceSettings.from_env()
    refusal = unverified_local_route_refusal(raw_cmd[0], settings.local_llm_base) or unnameable_local_endpoint_refusal(
        settings.local_llm_base, launcher="run"
    )
    if refusal:
        raise CommandExit(1, refusal)
    proxy_origin, proxy_host, proxy_port = proxy_origin_and_host(args.proxy_url, settings.proxy_port)
    if bypass_warning := agy_gateway_bypass_warning(raw_cmd[0], os.environ, proxy_port, settings.local_llm_base):
        print(bypass_warning, file=sys.stderr)

    env = os.environ.copy()
    env.update(env_builder(args.proxy_url, args.ca_cert))
    if settings.local_llm_base:
        require_local_server_names(proxy_port, started=False, proxy_host=proxy_host)
        name_local_server(env, raw_cmd[0], proxy_port, settings.local_llm_base, proxy_origin=proxy_origin)
    return exec_proc(raw_cmd, env)


def handle(args: Any) -> int:
    return handle_run(args)


def register(subparsers: Any) -> argparse.ArgumentParser:
    run_parser: argparse.ArgumentParser = subparsers.add_parser(
        "run",
        help="Run a command with inline proxy properties (avoids terminal session contamination)",
    )
    run_parser.add_argument(
        "--proxy-url",
        default=f"http://127.0.0.1:{CoherenceSettings.from_env().proxy_port}",
        help=f"Proxy URL (default: http://127.0.0.1:{DEFAULT_PROXY_PORT}, or the port in HOLON_PROXY_PORT)",
    )
    run_parser.add_argument(
        "--ca-cert",
        default=os.path.expanduser(os.path.join("~/.holon/proxy-ca", MITMPROXY_CA_CERT_FILENAME)),
        help="Path to CA certificate PEM",
    )
    refuse_endpoint_flags(run_parser)
    run_parser.add_argument("cmd", nargs=argparse.REMAINDER, help="Command and arguments to execute")
    run_parser.set_defaults(handler=handle, propagates_exit=True)
    return run_parser
