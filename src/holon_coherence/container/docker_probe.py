from __future__ import annotations

import shutil
import socket
import subprocess

from holon_coherence.container.local_model_args import LOCAL_MODEL_ENV_VAR
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR, LocalTarget, decode_targets
from holon_coherence.settings import CoherenceSettings

DOCKER_CMD_TIMEOUT_SECONDS = 5.0
CONTAINER_PROXY_PORT = 8080


def get_container_name(override: str | None = None) -> str:
    if override:
        return override
    return CoherenceSettings.from_env().container_name


def is_container_running(container_name: str | None = None) -> bool:
    name = container_name or get_container_name()
    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
        return res.returncode == 0 and res.stdout.strip().lower() == "true"
    except (subprocess.TimeoutExpired, OSError):
        return False


def _docker_port_output(name: str) -> str | None:
    try:
        res = subprocess.run(
            ["docker", "port", name, f"{CONTAINER_PROXY_PORT}/tcp"],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout
    try:
        fallback_res = subprocess.run(
            ["docker", "port", name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if fallback_res.returncode != 0:
        return None
    return fallback_res.stdout


def _mapped_host_port(line: str) -> int | None:
    host_part = line.strip().split("->")[-1].strip()
    if ":" not in host_part:
        return None
    try:
        return int(host_part.rsplit(":", 1)[1])
    except ValueError:
        return None


def is_container_bound_to_port(port: int, container_name: str | None = None) -> bool:
    output = _docker_port_output(container_name or get_container_name())
    if output is None:
        return False
    return any(_mapped_host_port(line) == port for line in output.splitlines() if line.strip())


def check_docker_daemon() -> tuple[bool, str]:
    if not shutil.which("docker"):
        return (
            False,
            "Error: Docker CLI is not installed or not found on PATH.\n"
            "Please install Docker to run the holon-coherence optimization proxy container.",
        )
    try:
        res = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
        if res.returncode != 0:
            return (
                False,
                "Error: Docker daemon is not running.\n"
                "Please start Docker Desktop or the Docker daemon to enable the optimization proxy.",
            )
    except subprocess.TimeoutExpired:
        return (
            False,
            "Error: Docker daemon connection timed out.\n"
            "Please ensure Docker Desktop or the Docker daemon is responding.",
        )
    return True, ""


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        if s.connect_ex((host, port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return False
        except OSError:
            return True


def _container_env_lines(container_name: str | None) -> list[str] | None:
    name = container_name or get_container_name()
    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CMD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    lines: list[str] = res.stdout.splitlines() if res.stdout else []
    return lines


def _env_value(lines: list[str], var: str) -> str:
    for line in lines:
        if line.startswith(f"{var}="):
            return line.split("=", 1)[1].strip()
    return ""


def container_host_local_spec(container_name: str | None = None) -> str:
    lines = _container_env_lines(container_name)
    return "" if lines is None else _env_value(lines, HOST_LOCAL_ENV_VAR)


def container_local_model(container_name: str | None = None) -> str | None:
    lines = _container_env_lines(container_name)
    return None if lines is None else _env_value(lines, LOCAL_MODEL_ENV_VAR)


def host_local_covered(required_spec: str, existing_spec: str) -> bool:
    required = decode_targets(required_spec)
    if not required:
        return True
    existing = decode_targets(existing_spec)

    def covered(target: LocalTarget) -> bool:
        return any(
            candidate.host == target.host and (candidate.port is None or candidate.port == target.port)
            for candidate in existing
        )

    return all(covered(target) for target in required)
