from __future__ import annotations

import contextlib
import enum
import http.client
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import replace
from typing import Any, NoReturn

from holon_coherence.ca_generator import generate_root_ca
from holon_coherence.command_errors import CommandExit
from holon_coherence.container.docker_probe import (
    CONTAINER_PROXY_PORT,
    DOCKER_CMD_TIMEOUT_SECONDS,
    check_docker_daemon,
    container_host_local_spec,
    get_container_name,
    host_local_covered,
    is_container_bound_to_port,
    is_container_running,
    is_port_in_use,
)
from holon_coherence.container.docker_run_args import (
    CA_CERT_FILENAME,
    CA_PEM_FILENAME,
    DEFAULT_IMAGE,
    DEFAULT_PROXY_PORT,
    DEFAULT_WEB_PORT,
    PRIVATE_CA_KEY_FILENAMES,
    PRIVATE_DIR_MODE,
    PRIVATE_FILE_MODE,
    ProxyLifecycleConfig,
    _build_docker_run_args,
    _harden_ca_key_files,
    _mount_dirs,
    _prepare_proxy_directories,
    docker_host_alias_args,
    host_local_container_args,
    is_start_passive,
)
from holon_coherence.container.image import ensure_docker_image
from holon_coherence.container.web_token import mitmweb_password_config, web_password_env_file
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR, decode_targets, encode_targets
from holon_coherence.settings import CoherenceSettings, in_container

__all__ = [
    "CA_CERT_FILENAME",
    "CA_PEM_FILENAME",
    "CONTAINER_PROXY_PORT",
    "DEFAULT_CONTAINER_NAME",
    "DEFAULT_IMAGE",
    "DEFAULT_PROXY_PORT",
    "DEFAULT_WEB_PORT",
    "DOCKER_CMD_TIMEOUT_SECONDS",
    "PORT_RELEASE_TIMEOUT_SECONDS",
    "PRIVATE_CA_KEY_FILENAMES",
    "PRIVATE_DIR_MODE",
    "PRIVATE_FILE_MODE",
    "PROXY_POLL_INTERVAL_SECONDS",
    "PROXY_READY_TIMEOUT_SECONDS",
    "CoherenceSettings",
    "ProxyLifecycle",
    "ProxyLifecycleConfig",
    "_build_docker_run_args",
    "check_docker_daemon",
    "container_host_local_spec",
    "docker_host_alias_args",
    "ensure_docker_image",
    "find_available_port",
    "generate_root_ca",
    "get_container_name",
    "host_local_container_args",
    "host_local_covered",
    "in_container",
    "is_container_bound_to_port",
    "is_container_running",
    "is_in_container",
    "is_port_in_use",
    "is_start_passive",
    "require_docker_daemon",
]

DEFAULT_CONTAINER_NAME = "holon-coherence-proxy"
PROXY_READY_TIMEOUT_SECONDS = 15.0
PROXY_POLL_INTERVAL_SECONDS = 0.2
PORT_RELEASE_TIMEOUT_SECONDS = 10.0

_READINESS_PATHS = ("/holon/api/metrics", "/_holon/metrics")
_READINESS_NETWORK_ERRORS = (
    urllib.error.URLError,
    ConnectionRefusedError,
    OSError,
    TimeoutError,
    http.client.RemoteDisconnected,
    http.client.HTTPException,
)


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
        return s.getsockname()[1]


def _fail(message: str) -> NoReturn:
    raise CommandExit(1, message)


class _Probe(enum.Enum):
    READY = "ready"
    NEXT_ENDPOINT = "next-endpoint"
    RETRY = "retry"


def _urlopen_no_proxy(req: urllib.request.Request, timeout: float) -> Any:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=timeout)


def _probe_readiness_url(url: str) -> _Probe:
    req = urllib.request.Request(url, headers={"User-Agent": "holon-coherence-readiness"})
    try:
        resp = _urlopen_no_proxy(req, timeout=1.0)
        try:
            status = getattr(resp, "status", None) or getattr(resp, "code", None)
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
    except urllib.error.HTTPError as exc:
        return _Probe.NEXT_ENDPOINT if exc.code == 404 else _Probe.RETRY
    except _READINESS_NETWORK_ERRORS:
        return _Probe.RETRY
    return _Probe.READY if status == 200 else _Probe.NEXT_ENDPOINT


def _probe_proxy_endpoints(port: int) -> bool:
    for path in _READINESS_PATHS:
        outcome = _probe_readiness_url(f"http://127.0.0.1:{port}{path}")
        if outcome is _Probe.READY:
            return True
        if outcome is _Probe.RETRY:
            return False
    return False


def _poll_until_ready(port: int, container_name: str, timeout: float, poll_interval: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_container_running(container_name):
            return False
        if _probe_proxy_endpoints(port):
            return True
        time.sleep(poll_interval)
    return False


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


class ProxyLifecycle:
    def __init__(self, config: ProxyLifecycleConfig | None = None) -> None:
        self.config = config or ProxyLifecycleConfig()

    @property
    def container_name(self) -> str:
        return self.config.container_name or get_container_name()

    def ensure_ca(self) -> tuple[str, str]:
        ca_path, cache_dir, logs_dir = _mount_dirs(self.config)
        _prepare_proxy_directories(ca_path, cache_dir, logs_dir)

        ca_cert = os.path.join(ca_path, CA_CERT_FILENAME)
        ca_pem = os.path.join(ca_path, CA_PEM_FILENAME)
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
        return _poll_until_ready(self.config.port, self.container_name, timeout_seconds, poll_interval)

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

    def _reconcile_bound_container(self, recreate_if_mismatch: bool) -> _Existing:
        required_spec = self.config.host_local_spec
        if not required_spec:
            return _Existing.REUSE
        existing_spec = container_host_local_spec(self.container_name)
        if host_local_covered(required_spec, existing_spec) or not recreate_if_mismatch:
            return _Existing.REUSE

        merged_spec = encode_targets((*decode_targets(existing_spec), *decode_targets(required_spec)))
        self.config = replace(self.config, host_local_spec=merged_spec)
        print(
            f"♻️  Running proxy container does not intercept {merged_spec}; recreating it. "
            "Other sessions sharing this proxy will briefly lose interception."
        )
        self.stop(self.container_name)
        self._wait_for_port_release()
        return _Existing.RECREATE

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
