from __future__ import annotations

import subprocess
from collections.abc import Callable

from holon_coherence.container.docker_probe import (
    DOCKER_CMD_TIMEOUT_SECONDS,
    container_host_local_spec,
    host_local_covered,
)
from holon_coherence.host_local import (
    HOST_LOCAL_ENV_VAR,
    decode_declared_servers,
    detect_host_addresses,
    encode_declared_servers,
)
from holon_coherence.local_server_groups import join_declared_specs

__all__ = [
    "announce_dropped_servers",
    "dropped_declared_servers",
    "format_dropped_servers_notice",
    "format_unreadable_running_servers_notice",
    "read_running_declared_spec",
    "reconcile_start_running_servers",
]


def dropped_declared_servers(running_spec: str, new_spec: str) -> tuple[str, ...]:
    return tuple(
        group[0].canonical
        for group in decode_declared_servers(running_spec)
        if not host_local_covered(encode_declared_servers((group,)), new_spec)
    )


def format_dropped_servers_notice(dropped: tuple[str, ...]) -> str:
    return (
        f"⚠️  Dropping the local server(s) declared by the running proxy: {', '.join(dropped)}; "
        "declare a local endpoint (--local-llm-base or HOLON_HOST_LOCAL_HOSTS) to keep them, "
        "or stop it first with `holon-coherence stop`."
    )


def format_unreadable_running_servers_notice(container_name: str = "") -> str:
    label = f" '{container_name}'" if container_name else ""
    return (
        f"⚠️  Could not read the local server(s) declared by the running proxy{label} before replacing it; "
        "any servers it declared may be dropped. Stop it first with `holon-coherence stop` to be sure."
    )


def _inspect_docker_stdout(args: list[str]) -> str | None:
    try:
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    return str(getattr(res, "stdout", "") or "")


def read_running_declared_spec(
    container_name: str,
    *,
    inspect_spec_fn: Callable[[str], str] | None = None,
) -> str | None:
    # why: callers in tests may stub container_host_local_spec directly without stubbing docker inspect
    if inspect_spec_fn is not None and inspect_spec_fn is not container_host_local_spec:
        return inspect_spec_fn(container_name)
    running_stdout = _inspect_docker_stdout(["docker", "inspect", "-f", "{{.State.Running}}", container_name])
    if running_stdout is None or running_stdout.strip().lower() != "true":
        return ""
    env_stdout = _inspect_docker_stdout(
        ["docker", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", container_name]
    )
    if env_stdout is None:
        return None
    prefix = f"{HOST_LOCAL_ENV_VAR}="
    for line in env_stdout.splitlines():
        if line.startswith(prefix):
            return line.split("=", 1)[1].strip()
    return ""


def announce_dropped_servers(
    running_spec: str | None,
    new_spec: str,
    *,
    container_name: str = "",
) -> tuple[str, ...]:
    if running_spec is None:
        print(format_unreadable_running_servers_notice(container_name))
        return ()
    dropped = dropped_declared_servers(running_spec, new_spec)
    if dropped:
        print(format_dropped_servers_notice(dropped))
    return dropped


def reconcile_start_running_servers(
    container_name: str,
    declared_spec: str,
    *,
    keep_existing: bool,
    running_spec: str | None,
    detect_addrs_fn: Callable[[], tuple[str, ...]] = detect_host_addresses,
) -> str:
    if running_spec is None:
        print(format_unreadable_running_servers_notice(container_name))
        return declared_spec
    if host_local_covered(running_spec, declared_spec):
        return declared_spec
    if not keep_existing:
        announce_dropped_servers(running_spec, declared_spec, container_name=container_name)
        return declared_spec
    kept = ", ".join(group[0].canonical for group in decode_declared_servers(running_spec))
    print(
        f"♻️  Keeping the local server(s) declared by the running proxy: {kept}. "
        "Stop it first with `holon-coherence stop` to drop them."
    )
    return join_declared_specs(running_spec, declared_spec, detect_addrs_fn)
