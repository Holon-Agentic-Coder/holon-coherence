from __future__ import annotations

import contextlib
import os
import sys
from dataclasses import dataclass

from holon_coherence.ca_generator import (
    HOLON_ROOT_CA_KEY_FILENAME,
    MITMPROXY_CA_PEM_FILENAME,
)
from holon_coherence.container.docker_probe import CONTAINER_PROXY_PORT, get_container_name
from holon_coherence.container.local_model_args import local_model_container_args
from holon_coherence.file_modes import OWNER_ONLY_DIR_MODE, OWNER_ONLY_FILE_MODE
from holon_coherence.host_local import GATEWAY_HOSTNAME, HOST_LOCAL_ENV_VAR
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings

DEFAULT_WEB_PORT = 8081
DEFAULT_IMAGE = "holon-coherence:latest"
PRIVATE_CA_KEY_FILENAMES = (MITMPROXY_CA_PEM_FILENAME, HOLON_ROOT_CA_KEY_FILENAME)
PRIVATE_DIR_MODE = OWNER_ONLY_DIR_MODE
PRIVATE_FILE_MODE = OWNER_ONLY_FILE_MODE
CAP_DROP_ALL_ARG = "--cap-drop=ALL"
NO_NEW_PRIVILEGES_ARG = "--security-opt=no-new-privileges"
MEMORY_LIMIT_ARG = "--memory=1g"
PIDS_LIMIT_ARG = "--pids-limit=512"
READ_ONLY_ROOT_ARG = "--read-only"
TMPFS_FLAG = "--tmpfs"
# why: /tmp must stay writable under the read-only root; the wire-log bind mount at /tmp/wire_logs layers over it.
TMP_TMPFS_SPEC = "/tmp:rw,nosuid,size=64m"
# why: start --web writes ~/.holon/web-token under the read-only root; the cache bind mount layers over this tmpfs.
HOLON_HOME_TMPFS_SPEC = "/home/mitmproxy/.holon:rw,nosuid,size=64m"


def is_start_passive(passive_flag: bool = False) -> bool:
    if passive_flag:
        return True
    settings = CoherenceSettings.from_env()
    return settings.passive_monitoring or not settings.token_reduction


def docker_host_alias_args() -> list[str]:
    return ["--add-host", f"{GATEWAY_HOSTNAME}:host-gateway"]


def host_local_container_args(host_local_spec: str) -> list[str]:
    if not host_local_spec:
        return []
    return ["-e", f"{HOST_LOCAL_ENV_VAR}={host_local_spec}"]


@dataclass(frozen=True)
class ProxyLifecycleConfig:
    port: int = DEFAULT_PROXY_PORT
    web_port: int | None = None
    container_name: str | None = None
    image: str = DEFAULT_IMAGE
    host_local_spec: str = ""
    local_model: str | None = None
    passive: bool = False
    web_password: str | None = None
    ca_dir: str = "~/.holon/proxy-ca"
    cache_dir: str = "~/.holon/cache"
    logs_dir: str = "~/.holon/logs"
    detach: bool = True
    rebuild: bool = False
    world_accessible_mounts: bool = False


def _mount_dirs(config: ProxyLifecycleConfig) -> tuple[str, str, str]:
    return (
        os.path.expanduser(config.ca_dir),
        os.path.expanduser(config.cache_dir),
        os.path.expanduser(config.logs_dir),
    )


def _prepare_proxy_directories(ca_dir: str, cache_dir: str, logs_dir: str) -> None:
    for d in (ca_dir, cache_dir, logs_dir):
        os.makedirs(d, mode=PRIVATE_DIR_MODE, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(d, PRIVATE_DIR_MODE)


def _harden_ca_key_files(ca_dir: str) -> None:
    with contextlib.suppress(OSError):
        for fname in os.listdir(ca_dir):
            if fname in PRIVATE_CA_KEY_FILENAMES or fname.endswith(".key"):
                path = os.path.join(ca_dir, fname)
                with contextlib.suppress(OSError):
                    os.chmod(path, PRIVATE_FILE_MODE)


def _docker_user_args() -> list[str]:
    if not sys.platform.startswith("linux"):
        return []
    if not (hasattr(os, "getuid") and hasattr(os, "getgid")):
        return []
    return ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/home/mitmproxy"]


def _container_hardening_args() -> list[str]:
    return [
        CAP_DROP_ALL_ARG,
        NO_NEW_PRIVILEGES_ARG,
        MEMORY_LIMIT_ARG,
        PIDS_LIMIT_ARG,
        READ_ONLY_ROOT_ARG,
        TMPFS_FLAG,
        TMP_TMPFS_SPEC,
        TMPFS_FLAG,
        HOLON_HOME_TMPFS_SPEC,
    ]


def _web_inspector_args(actual_web_port: int | None, env_file: str | None = None) -> list[str]:
    if actual_web_port is None:
        return []
    args = ["-p", f"127.0.0.1:{actual_web_port}:{DEFAULT_WEB_PORT}"]
    if env_file:
        args.extend(["--env-file", env_file])
    return args


def _build_docker_run_args(
    config: ProxyLifecycleConfig, actual_port: int, actual_web_port: int | None, env_file: str | None = None
) -> list[str]:
    name = config.container_name or get_container_name()
    ca_dir, cache_dir, logs_dir = _mount_dirs(config)
    passive = is_start_passive(config.passive)
    cmd = [
        "docker",
        "run",
        "-d" if config.detach else "--rm",
        "--init",
        *_container_hardening_args(),
        "--name",
        name,
        *docker_host_alias_args(),
        *_docker_user_args(),
        "-p",
        f"127.0.0.1:{actual_port}:{CONTAINER_PROXY_PORT}",
        "-v",
        f"{ca_dir}:/home/mitmproxy/.mitmproxy",
        "-v",
        f"{cache_dir}:/home/mitmproxy/.holon/cache",
        "-v",
        f"{logs_dir}:/tmp/wire_logs",
        "-e",
        "HOLON_IN_CONTAINER=1",
        "-e",
        "WIRE_LOG_DIR=/tmp/wire_logs",
        "-e",
        f"HOLON_PROXY_PORT={actual_port}",
        "-e",
        f"COHERENCE_TOKEN_REDUCTION={'0' if passive else '1'}",
        "-e",
        f"HOLON_PASSIVE_MONITORING={'1' if passive else '0'}",
        *host_local_container_args(config.host_local_spec),
        *local_model_container_args(config.local_model),
        *_web_inspector_args(actual_web_port, env_file),
        config.image,
        "start",
        "--port",
        str(CONTAINER_PROXY_PORT),
    ]
    if actual_web_port is not None:
        cmd.extend(["--web", "--web-port", str(DEFAULT_WEB_PORT)])
    return cmd
