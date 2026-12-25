from __future__ import annotations

import subprocess
from dataclasses import dataclass

from holon_coherence.container.docker_probe import (
    DOCKER_CMD_TIMEOUT_SECONDS,
    host_local_covered,
)
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR, decode_declared_servers, encode_declared_servers

__all__ = [
    "RunningServerDeclaration",
    "announce_dropped_servers",
    "dropped_server_names",
    "read_running_server_declaration",
]


@dataclass(frozen=True)
class RunningServerDeclaration:
    running: bool
    spec: str | None


def _container_is_running(container_name: str) -> bool:
    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", container_name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    stdout = getattr(res, "stdout", None) or ""
    return res.returncode == 0 and stdout.strip().lower() == "true"


def read_running_server_declaration(container_name: str, *, assume_running: bool = False) -> RunningServerDeclaration:
    if not assume_running and not _container_is_running(container_name):
        return RunningServerDeclaration(running=False, spec="")
    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", container_name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return RunningServerDeclaration(running=True, spec=None)
    if res.returncode != 0:
        return RunningServerDeclaration(running=True, spec=None)
    stdout = getattr(res, "stdout", None) or ""
    for line in stdout.splitlines():
        if line.startswith(f"{HOST_LOCAL_ENV_VAR}="):
            return RunningServerDeclaration(running=True, spec=line.split("=", 1)[1].strip())
    return RunningServerDeclaration(running=True, spec="")


def dropped_server_names(running_spec: str, new_spec: str) -> tuple[str, ...]:
    return tuple(
        group[0].canonical
        for group in decode_declared_servers(running_spec)
        if not host_local_covered(encode_declared_servers((group,)), new_spec)
    )


def announce_dropped_servers(declaration: RunningServerDeclaration, new_spec: str) -> None:
    if not declaration.running:
        return
    if declaration.spec is None:
        print(
            "⚠️  Could not read the local server(s) declared by the running proxy before replacing it; "
            "stop it first with `holon-coherence stop` if you need to inspect or preserve them."
        )
        return
    dropped = dropped_server_names(declaration.spec, new_spec)
    if dropped:
        print(
            f"⚠️  Dropping the local server(s) declared by the running proxy: {', '.join(dropped)}; "
            "declare a local endpoint (--local-llm-base or HOLON_HOST_LOCAL_HOSTS) to keep them, "
            "or stop it first with `holon-coherence stop`."
        )
