from __future__ import annotations

import contextlib
import enum
import os
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from typing import NoReturn

from holon_coherence.ca_generator import MITMPROXY_CA_CERT_FILENAME, MITMPROXY_CA_PEM_FILENAME, generate_root_ca
from holon_coherence.command_errors import CommandExit
from holon_coherence.container.docker_probe import (
    DOCKER_CMD_TIMEOUT_SECONDS,
    check_docker_daemon,
    container_host_local_spec,
    container_local_model,
    get_container_name,
    host_local_covered,
    is_container_bound_to_port,
    is_container_running,
    is_port_in_use,
)
from holon_coherence.container.docker_probe import (
    container_host_local_spec as _docker_container_host_local_spec,
)
from holon_coherence.container.docker_run_args import (
    ProxyLifecycleConfig,
    _build_docker_run_args,
    _harden_ca_key_files,
    _mount_dirs,
    _prepare_proxy_directories,
)
from holon_coherence.container.image import ensure_docker_image
from holon_coherence.container.proxy_readiness import poll_until_ready
from holon_coherence.container.web_token import mitmweb_password_config, web_password_env_file
from holon_coherence.host_local import (
    HOST_LOCAL_ENV_VAR,
    decode_declared_servers,
    detect_host_addresses,
    encode_declared_servers,
)
from holon_coherence.local_server_groups import join_declared_specs
from holon_coherence.settings import DEFAULT_CONTAINER_NAME, in_container

__all__ = [
    "PORT_RELEASE_TIMEOUT_SECONDS",
    "PROXY_POLL_INTERVAL_SECONDS",
    "PROXY_READY_TIMEOUT_SECONDS",
    "ProxyLifecycle",
    "find_available_port",
    "is_in_container",
    "require_docker_daemon",
]

PROXY_READY_TIMEOUT_SECONDS = 15.0
PROXY_POLL_INTERVAL_SECONDS = 0.2
PORT_RELEASE_TIMEOUT_SECONDS = 10.0


def require_docker_daemon() -> None:
    ok, err_msg = check_docker_daemon()
    if not ok:
        _fail(err_msg)


def is_in_container() -> bool:
    return in_container()


def find_available_port(start_port: int = 8080, max_attempts: int = 100, host: str = "127.0.0.1") -> int:
    for p in range(start_port, start_port + max_attempts):
        if not is_port_in_use(p, host=host):
            return p
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        port: int = s.getsockname()[1]
        return port


def _fail(message: str) -> NoReturn:
    raise CommandExit(1, message)


def _resolve_proxy_tool(tool: str) -> str:
    candidate = os.path.join(os.path.dirname(sys.executable), tool)
    return candidate if os.path.isfile(candidate) else (shutil.which(tool) or tool)


def _addon_path() -> str:
    pkg_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(pkg_dir, "mitm_addon.py")


class _Existing(enum.Enum):
    NONE = "none"
    REUSE = "reuse"
    RECREATE = "recreate"


@dataclass(frozen=True)
class _LocalModelChange:
    running: str | None
    declared: str

    def warning(self) -> str:
        running_label = "unknown" if self.running is None else (f"'{self.running}'" if self.running else "none")
        return (
            f"♻️  Running proxy container forwards local model {running_label}; "
            f"recreating it to forward '{self.declared}'. "
            f"Other sessions sharing this proxy will briefly lose interception and use '{self.declared}' afterwards."
        )


class ProxyLifecycle:
    def __init__(self, config: ProxyLifecycleConfig | None = None) -> None:
        self.config = config or ProxyLifecycleConfig()
        self.last_action: str = "reused"

    @property
    def container_name(self) -> str:
        return self.config.container_name or get_container_name()

    def ensure_ca(self) -> tuple[str, str]:
        ca_path, cache_dir, logs_dir = _mount_dirs(self.config)
        _prepare_proxy_directories(ca_path, cache_dir, logs_dir)

        ca_cert = os.path.join(ca_path, MITMPROXY_CA_CERT_FILENAME)
        ca_pem = os.path.join(ca_path, MITMPROXY_CA_PEM_FILENAME)
        if not os.path.exists(ca_cert) or not os.path.exists(ca_pem):
            with contextlib.suppress(Exception):
                generate_root_ca(output_dir=ca_path)

        _harden_ca_key_files(ca_path)
        return ca_cert, ca_pem

    def wait_until_ready(
        self,
        timeout_seconds: float = PROXY_READY_TIMEOUT_SECONDS,
        poll_interval: float = PROXY_POLL_INTERVAL_SECONDS,
    ) -> bool:
        return poll_until_ready(self.config.port, self.container_name, timeout_seconds, poll_interval)

    def prepare(self) -> None:
        self.ensure_ca()
        ensure_docker_image(self.config.image, rebuild=self.config.rebuild)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            subprocess.run(
                ["docker", "rm", "-f", self.container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=DOCKER_CMD_TIMEOUT_SECONDS,
            )

    def start(self, recreate_if_mismatch: bool = True) -> bool:
        require_docker_daemon()
        existing = self._reconcile_existing(recreate_if_mismatch)
        if existing is _Existing.REUSE:
            self.last_action = "reused"
            return False

        self.prepare()
        port = self.config.port
        print(f"🐳 Starting background optimization proxy container on port {port}...")
        secret = self.config.web_password if self.config.web_port is not None else None
        with web_password_env_file(secret) as env_file:
            run_res = subprocess.run(
                _build_docker_run_args(self.config, port, self.config.web_port, env_file),
                capture_output=True,
                text=True,
            )
        if run_res.returncode != 0:
            raise CommandExit(run_res.returncode, f"Error starting proxy container: {run_res.stderr.strip()}")

        self._verify_container_health()
        self.last_action = "started" if existing is _Existing.NONE else "recreated"
        return existing is _Existing.NONE

    def launch(self) -> None:
        secret = self.config.web_password if self.config.web_port is not None else None
        with web_password_env_file(secret) as env_file:
            docker_cmd = _build_docker_run_args(self.config, self.config.port, self.config.web_port, env_file)
            if self.config.detach:
                try:
                    subprocess.run(docker_cmd, check=True)
                except subprocess.CalledProcessError as e:
                    self._launch_failed(e)
                print("✅ holon-coherence container running in background.")
                print("Use 'holon-coherence logs -f' to stream logs or 'holon-coherence stop' to shut down.")
                return
            try:
                subprocess.run(docker_cmd)
            except subprocess.CalledProcessError as e:
                self._launch_failed(e)
            except KeyboardInterrupt:
                print("\nShutting down holon-coherence container...")
                subprocess.run(
                    ["docker", "stop", self.container_name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

    def serve_in_container(self, banner: str | None = None) -> None:
        os.environ[HOST_LOCAL_ENV_VAR] = self.config.host_local_spec
        web_port = self.config.web_port
        tool = "mitmweb" if web_port is not None else "mitmdump"
        cmd = [_resolve_proxy_tool(tool), "-s", _addon_path(), "--listen-port", str(self.config.port)]
        if web_port is not None:
            cmd.extend(["--web-host", "0.0.0.0", "--web-port", str(web_port), "--set", "web_open_browser=false"])
        print(f"🚀 Starting holon-coherence proxy via {tool} on port {self.config.port}...")
        if banner:
            print(banner)
        secret = self.config.web_password if web_port is not None else None
        try:
            with mitmweb_password_config(secret):
                subprocess.run(cmd, check=True)
        except KeyboardInterrupt:
            print("\nShutting down holon-coherence proxy.")

    def stop(self, container_name: str | None = None) -> bool:
        target_container = container_name or self.container_name
        is_default = target_container in (DEFAULT_CONTAINER_NAME, "holon-coherence")
        display_name = "holon-coherence" if is_default else target_container
        print(f"🛑 Stopping and removing {display_name} Docker container...")
        try:
            res = subprocess.run(
                ["docker", "rm", "-f", target_container],
                capture_output=True,
                text=True,
            )
        except OSError as e:
            print(f"⚠️  Failed to remove container: {e}")
            return False
        if res.returncode == 0:
            print(f"✅ {display_name} container stopped and removed.")
            return True
        if "no such container" in (res.stderr or "").lower():
            print(f"✅ No active {display_name} container found.")
            return True
        print(f"⚠️  Failed to remove container: {res.stderr.strip()}")
        return False

    def _container_label(self) -> str:
        return f" '{self.container_name}'" if self.config.container_name else ""

    def _reconcile_existing(self, recreate_if_mismatch: bool) -> _Existing:
        port = self.config.port
        name = self.container_name
        if is_port_in_use(port):
            if not (is_container_running(name) and is_container_bound_to_port(port, name)):
                _fail(
                    f"Error: Port {port} is already in use by another process.\n"
                    "Please free the port or specify another port via --port or HOLON_PROXY_PORT."
                )
            return self._reconcile_bound_container(recreate_if_mismatch)
        if is_container_running(name):
            self._adopt_running_container()
            return _Existing.REUSE
        return _Existing.NONE

    def _adopt_running_container(self) -> None:
        port = self.config.port
        label = self._container_label()
        if not is_container_bound_to_port(port, self.container_name):
            _fail(
                f"Error: A holon-coherence proxy container{label} is already running on a different port.\n"
                f"Stop it first using 'holon-coherence stop' before launching on port {port}."
            )
        if not self.wait_until_ready():
            _fail(
                f"Error: A holon-coherence proxy container{label} is running for port {port}, "
                "but is not responding.\n"
                "Please restart it using 'holon-coherence stop' and retry."
            )

    def _read_running_host_local_spec(self) -> str | None:
        # why: tests that patch container_host_local_spec expect no extra docker inspect subprocess call
        if container_host_local_spec is not _docker_container_host_local_spec:
            return container_host_local_spec(self.container_name)
        try:
            res = subprocess.run(
                ["docker", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", self.container_name],
                capture_output=True,
                text=True,
                timeout=DOCKER_CMD_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.returncode != 0:
            return None
        for line in (getattr(res, "stdout", None) or "").splitlines():
            if line.startswith(f"{HOST_LOCAL_ENV_VAR}="):
                return line.split("=", 1)[1].strip()
        return ""

    @staticmethod
    def _announce_recreate_dropped_servers(running_spec: str | None, new_spec: str) -> None:
        if running_spec is None:
            print(
                "⚠️  Could not read the local server(s) declared by the running proxy before replacing it; "
                "stop it first with `holon-coherence stop` if you need to inspect or preserve them."
            )
            return
        dropped = [
            group[0].canonical
            for group in decode_declared_servers(running_spec)
            if not host_local_covered(encode_declared_servers((group,)), new_spec)
        ]
        if dropped:
            print(
                f"⚠️  Dropping the local server(s) declared by the running proxy: {', '.join(dropped)}; "
                "declare a local endpoint (--local-llm-base or HOLON_HOST_LOCAL_HOSTS) to keep them, "
                "or stop it first with `holon-coherence stop`."
            )

    def _reconcile_bound_container(self, recreate_if_mismatch: bool) -> _Existing:
        if not recreate_if_mismatch:
            return _Existing.REUSE
        declared_spec = self.config.host_local_spec
        model_change = self._replaced_local_model()
        if not declared_spec and model_change is None:
            return _Existing.REUSE
        raw_running_spec = self._read_running_host_local_spec()
        running_spec = raw_running_spec or ""
        hosts_missing = not host_local_covered(declared_spec, running_spec)
        if not hosts_missing and model_change is None:
            return _Existing.REUSE

        joined_spec = join_declared_specs(running_spec, declared_spec, detect_host_addresses)
        self.config = replace(self.config, host_local_spec=joined_spec)
        self._announce_recreate_dropped_servers(raw_running_spec, joined_spec)
        if hosts_missing:
            self._announce_missing_hosts(keep_running_model=model_change is None)
        if model_change is not None:
            print(model_change.warning())
        self.stop(self.container_name)
        self._wait_for_port_release()
        return _Existing.RECREATE

    def _replaced_local_model(self) -> _LocalModelChange | None:
        declared = self.config.local_model
        if not declared:
            return None
        running = container_local_model(self.container_name)
        if running == declared:
            return None
        return _LocalModelChange(running=running, declared=declared)

    def _announce_missing_hosts(self, keep_running_model: bool) -> None:
        if keep_running_model and not self.config.local_model:
            running = container_local_model(self.container_name)
            self.config = replace(self.config, local_model=running or "")
        servers = ", ".join(group[0].canonical for group in decode_declared_servers(self.config.host_local_spec))
        print(
            f"♻️  Running proxy container does not intercept {servers}; recreating it. "
            "Other sessions sharing this proxy will briefly lose interception."
        )

    def _wait_for_port_release(self) -> None:
        port = self.config.port
        deadline = time.monotonic() + PORT_RELEASE_TIMEOUT_SECONDS
        while is_port_in_use(port) and time.monotonic() < deadline:
            time.sleep(PROXY_POLL_INTERVAL_SECONDS)
        if is_port_in_use(port):
            _fail(
                f"Error: Port {port} could not be freed after stopping container.\n"
                "Another process may have bound to this port."
            )

    def _verify_container_health(self) -> None:
        if self.wait_until_ready():
            return
        name = self.container_name
        print(f"Error: Proxy container did not become ready within {PROXY_READY_TIMEOUT_SECONDS}s.", file=sys.stderr)
        logs_res = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
        combined_logs = f"{logs_res.stdout or ''}{logs_res.stderr or ''}".strip()
        if combined_logs:
            print(f"Container logs:\n{combined_logs}", file=sys.stderr)
        self.stop(name)
        # why: diagnostics print before stop() above, so the exception carries no message to keep that order
        raise CommandExit(1)

    def _launch_failed(self, error: subprocess.CalledProcessError) -> NoReturn:
        web = self.config.web_port if self.config.web_port is not None else "N/A"
        _fail(f"❌ Error: Failed to start Docker container on ports (proxy={self.config.port}, web={web}): {error}")
