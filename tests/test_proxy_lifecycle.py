from __future__ import annotations

import ast
import itertools
import os
import stat
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import pytest

from holon_coherence.ca_generator import MITMPROXY_CA_CERT_FILENAME, MITMPROXY_CA_PEM_FILENAME
from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.start import ensure_proxy_running, wait_for_proxy_ready
from holon_coherence.container.docker_probe import container_local_model, get_container_name, host_local_covered
from holon_coherence.container.docker_run_args import ProxyLifecycleConfig, is_start_passive
from holon_coherence.container.lifecycle import ProxyLifecycle, is_in_container
from holon_coherence.host_local import (
    HOST_LOCAL_ENV_VAR,
    LocalTarget,
    decode_declared_servers,
    decode_targets,
    encode_declared_servers,
)
from holon_coherence.proxy_capability import capability_document
from holon_coherence.settings import CoherenceSettings
from tests.recorder import Recorder

LIFECYCLE = "holon_coherence.container.lifecycle"
READINESS = "holon_coherence.container.proxy_readiness"


def _config(tmp_path: Path, **overrides: object) -> ProxyLifecycleConfig:
    dirs = {
        "ca_dir": str(tmp_path / "proxy-ca"),
        "cache_dir": str(tmp_path / "cache"),
        "logs_dir": str(tmp_path / "logs"),
    }
    kwargs: dict[str, Any] = {**dirs, **overrides}
    return ProxyLifecycleConfig(**kwargs)


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def _completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class _AlwaysRaises:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def __call__(self, *args: object, **kwargs: object) -> NoReturn:
        self.calls.append((args, kwargs))
        raise self.error


def _stub_docker_ready(monkeypatch: pytest.MonkeyPatch, port_in_use: object, container_running: object) -> None:
    monkeypatch.setattr(f"{LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{LIFECYCLE}.is_port_in_use", port_in_use)
    monkeypatch.setattr(f"{LIFECYCLE}.is_container_running", container_running)


def _stub_fresh_start(monkeypatch: pytest.MonkeyPatch, run: object) -> Recorder:
    image = Recorder.returning(None)
    _stub_docker_ready(monkeypatch, Recorder.returning(False), Recorder.returning(False))
    monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))
    monkeypatch.setattr(f"{LIFECYCLE}.ensure_docker_image", image)
    monkeypatch.setattr(subprocess, "run", run)
    return image


class TestProxyLifecycleCA:
    def test_creates_private_directories(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path))
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        lifecycle.ensure_ca()
        for name in ("proxy-ca", "cache", "logs"):
            assert (tmp_path / name).is_dir()
            assert _mode(tmp_path / name) == 0o700

    def test_enforces_restrictive_permissions_even_when_world_accessible_requested(self, tmp_path: Path) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, world_accessible_mounts=True))
        ca_dir = tmp_path / "proxy-ca"
        cache_dir = tmp_path / "cache"
        logs_dir = tmp_path / "logs"
        for directory in (ca_dir, cache_dir, logs_dir):
            directory.mkdir()
            os.chmod(directory, 0o777)
        (ca_dir / MITMPROXY_CA_CERT_FILENAME).write_text("cert")
        (ca_dir / MITMPROXY_CA_PEM_FILENAME).write_text("pem")
        (ca_dir / "holon-root-ca.key").write_text("key")
        os.chmod(ca_dir / MITMPROXY_CA_PEM_FILENAME, 0o666)
        os.chmod(ca_dir / "holon-root-ca.key", 0o666)
        lifecycle.ensure_ca()
        assert _mode(ca_dir) == 0o700
        assert _mode(cache_dir) == 0o700
        assert _mode(logs_dir) == 0o700
        assert _mode(ca_dir / MITMPROXY_CA_PEM_FILENAME) == 0o600
        assert _mode(ca_dir / "holon-root-ca.key") == 0o600

    def test_skips_generation_when_ca_files_exist(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        ca_dir = tmp_path / "proxy-ca"
        ca_dir.mkdir()
        (ca_dir / MITMPROXY_CA_CERT_FILENAME).write_text("cert")
        (ca_dir / MITMPROXY_CA_PEM_FILENAME).write_text("pem")
        generate = Recorder.returning(None)
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", generate)
        cert, pem = ProxyLifecycle(_config(tmp_path)).ensure_ca()
        assert generate.calls == []
        assert cert == str(ca_dir / MITMPROXY_CA_CERT_FILENAME)
        assert pem == str(ca_dir / MITMPROXY_CA_PEM_FILENAME)

    def test_generates_ca_when_files_missing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        ca_dir = tmp_path / "proxy-ca"
        ca_dir.mkdir()
        cert_only_without_pem_key = ca_dir / MITMPROXY_CA_CERT_FILENAME
        cert_only_without_pem_key.write_text("cert")
        generate = Recorder.returning(None)
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", generate)
        ProxyLifecycle(_config(tmp_path)).ensure_ca()
        assert generate.calls == [((), {"output_dir": str(ca_dir)})]

    def test_ca_dir_override(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        other = tmp_path / "other-ca"
        generate = Recorder.returning(None)
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", generate)
        cert, _pem = ProxyLifecycle(_config(tmp_path, ca_dir=str(other))).ensure_ca()
        assert generate.calls == [((), {"output_dir": str(other)})]
        assert cert == str(other / MITMPROXY_CA_CERT_FILENAME)

    def test_generation_failure_is_not_fatal(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", _AlwaysRaises(RuntimeError("no openssl")))
        cert, _pem = ProxyLifecycle(_config(tmp_path)).ensure_ca()
        assert cert.endswith(MITMPROXY_CA_CERT_FILENAME)


class TestProxyLifecycleWaitUntilReady:
    def test_immediate_200(self, monkeypatch: pytest.MonkeyPatch) -> None:
        urlopen = Recorder.returning(SimpleNamespace(status=200))
        sleep = Recorder.returning(None)
        monkeypatch.setattr(f"{READINESS}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{READINESS}._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(time, "sleep", sleep)
        assert ProxyLifecycle(ProxyLifecycleConfig(port=9191)).wait_until_ready() is True
        assert urlopen.calls[-1][0][0].full_url == "http://127.0.0.1:9191/holon/api/metrics"
        assert sleep.calls == []

    def test_fails_fast_when_container_stops(self, monkeypatch: pytest.MonkeyPatch) -> None:
        running = Recorder(True, False)
        monkeypatch.setattr(f"{READINESS}.is_container_running", running)
        monkeypatch.setattr(
            f"{READINESS}._urlopen_no_proxy", _AlwaysRaises(urllib.error.URLError(ConnectionRefusedError()))
        )
        monkeypatch.setattr(time, "sleep", Recorder.returning(None))
        assert ProxyLifecycle(ProxyLifecycleConfig(container_name="box")).wait_until_ready() is False
        assert running.calls[0][0][0] == "box"

    def test_retries_transient_errors_until_deadline(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clock = [0.0]
        sleeps: list[float] = []

        def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            clock[0] += seconds

        fake_time = SimpleNamespace(monotonic=lambda: clock[0], sleep=fake_sleep)
        urlopen = _AlwaysRaises(urllib.error.URLError(ConnectionRefusedError()))
        monkeypatch.setattr(f"{READINESS}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{READINESS}._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(f"{READINESS}.time", fake_time)
        assert ProxyLifecycle().wait_until_ready(timeout_seconds=1.0, poll_interval=0.25) is False
        assert len(urlopen.calls) == 4
        assert len(sleeps) == 4

    def test_retry_then_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        responses = [urllib.error.URLError(ConnectionRefusedError()), SimpleNamespace(status=200)]
        sleep = Recorder.returning(None)
        monkeypatch.setattr(f"{READINESS}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{READINESS}._urlopen_no_proxy", Recorder(*responses))
        monkeypatch.setattr(time, "sleep", sleep)
        assert ProxyLifecycle().wait_until_ready() is True
        assert len(sleep.calls) == 1


class TestProxyLifecycleStart:
    def test_docker_unavailable_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            f"{LIFECYCLE}.check_docker_daemon", Recorder.returning((False, "Error: Docker daemon is not running."))
        )
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle().start()
        assert exc_info.value.exit_code == 1
        assert "Docker daemon is not running" in (exc_info.value.message or "")

    def test_launches_fresh_container(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, port=9292, container_name="box", host_local_spec="localhost:8081"))
        run = Recorder.returning(_completed())
        image = _stub_fresh_start(monkeypatch, run)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        assert lifecycle.start() is True
        assert image.calls == [(("holon-coherence:latest",), {"rebuild": False})]
        assert run.calls[0][0][0] == ["docker", "rm", "-f", "box"]
        docker_cmd = run.calls[1][0][0]
        assert docker_cmd[:4] == ["docker", "run", "-d", "--init"]
        assert "127.0.0.1:9292:8080" in docker_cmd
        assert f"{tmp_path / 'proxy-ca'}:/home/mitmproxy/.mitmproxy" in docker_cmd
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:8081" in docker_cmd
        assert "HOLON_PROXY_PORT=9292" in docker_cmd
        assert docker_cmd[-4:] == ["holon-coherence:latest", "start", "--port", "8080"]

    def test_docker_run_passes_host_uid_gid_on_linux(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from holon_coherence.container.docker_run_args import _build_docker_run_args

        config = _config(tmp_path)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(os, "getuid", Recorder.returning(1001), raising=False)
        monkeypatch.setattr(os, "getgid", Recorder.returning(127), raising=False)
        cmd = _build_docker_run_args(config, 8080, None)
        user_idx = cmd.index("--user")
        assert cmd[user_idx + 1] == "1001:127"
        assert "HOME=/home/mitmproxy" in cmd

    def test_docker_run_omits_user_flag_on_non_linux(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from holon_coherence.container.docker_run_args import _build_docker_run_args

        config = _config(tmp_path)
        with monkeypatch.context() as scoped:
            scoped.setattr(sys, "platform", "darwin")
            cmd = _build_docker_run_args(config, 8080, None)
        assert "--user" not in cmd
        assert "HOME=/home/mitmproxy" not in cmd

    def test_reuses_healthy_bound_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder()
        _stub_docker_ready(monkeypatch, Recorder.returning(True), Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        assert ProxyLifecycle().start() is False
        assert run.calls == []

    def test_port_held_by_foreign_process_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _stub_docker_ready(monkeypatch, Recorder.returning(True), Recorder.returning(False))
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle(ProxyLifecycleConfig(port=9393)).start()
        assert exc_info.value.exit_code == 1
        assert "Port 9393 is already in use by another process" in (exc_info.value.message or "")

    def test_named_container_on_other_port_names_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _stub_docker_ready(monkeypatch, Recorder.returning(False), Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(False))
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle(ProxyLifecycleConfig(port=9494, container_name="box")).start()
        assert exc_info.value.exit_code == 1
        assert "proxy container 'box' is already running on a different port" in (exc_info.value.message or "")

    def test_recreates_container_missing_host_local_target(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081"))
        stop = Recorder.returning(True)
        run = Recorder.returning(_completed())
        _stub_fresh_start(monkeypatch, run)
        _stub_docker_ready(monkeypatch, Recorder(True, False, False), Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434"))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        assert lifecycle.start() is False
        assert stop.calls == [(("holon-coherence-proxy",), {})]
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434,localhost:8081" in run.calls[-1][0][0]
        assert lifecycle.config.host_local_spec == "localhost:11434,localhost:8081"

    def test_mismatch_reused_when_recreation_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = Recorder.returning(True)
        _stub_docker_ready(monkeypatch, Recorder.returning(True), Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434"))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        lifecycle = ProxyLifecycle(ProxyLifecycleConfig(host_local_spec="localhost:8081"))
        assert lifecycle.start(recreate_if_mismatch=False) is False
        assert stop.calls == []

    def test_docker_run_failure_exits_with_its_code(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _stub_fresh_start(monkeypatch, Recorder(_completed(), _completed(returncode=125, stderr="boom\n")))
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle(_config(tmp_path)).start()
        assert exc_info.value.exit_code == 125
        assert "Error starting proxy container: boom" in (exc_info.value.message or "")

    def test_unready_container_dumps_logs_and_is_removed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        logs = _completed(stdout="addon loaded\n", stderr="Traceback: bind failed\n")
        stop = Recorder.returning(True)
        _stub_fresh_start(monkeypatch, Recorder(_completed(), _completed(), logs))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(False))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle(_config(tmp_path, container_name="box")).start()
        assert exc_info.value.exit_code == 1
        assert exc_info.value.message is None
        assert stop.calls == [(("box",), {})]
        err = capsys.readouterr().err
        assert "did not become ready" in err
        assert "addon loaded" in err
        assert "Traceback: bind failed" in err

    def test_start_passes_web_password_via_private_env_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lifecycle = ProxyLifecycle(
            _config(tmp_path, port=9292, web_port=8091, web_password="start-secret-tok", container_name="box")
        )
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
            if cmd[:2] == ["docker", "run"]:
                observed["cmd"] = list(cmd)
                env_file = Path(cmd[cmd.index("--env-file") + 1])
                observed["env_file"] = env_file
                observed["mode"] = _mode(env_file)
                observed["content"] = env_file.read_text(encoding="utf-8")
            return _completed()

        _stub_fresh_start(monkeypatch, fake_run)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        assert lifecycle.start() is True

        docker_cmd = observed["cmd"]
        assert isinstance(docker_cmd, list)
        assert "--env-file" in docker_cmd
        assert "HOLON_COHERENCE_WEB_PASSWORD=start-secret-tok" not in docker_cmd
        assert not any("start-secret-tok" in arg for arg in docker_cmd)
        assert observed["mode"] == 0o600
        assert observed["content"] == "HOLON_COHERENCE_WEB_PASSWORD=start-secret-tok\n"
        env_file = observed["env_file"]
        assert isinstance(env_file, Path)
        assert not env_file.exists()


class TestProxyLifecycleLaunchAndServe:
    def test_launch_attached_with_inspector(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        config = _config(tmp_path, port=8080, web_port=8090, web_password="tok", detach=False, passive=True)
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
            observed["cmd"] = list(cmd)
            env_file = Path(cmd[cmd.index("--env-file") + 1])
            observed["env_file"] = env_file
            observed["mode"] = _mode(env_file)
            observed["content"] = env_file.read_text(encoding="utf-8")
            return _completed()

        monkeypatch.setattr(subprocess, "run", fake_run)
        ProxyLifecycle(config).launch()
        docker_cmd = observed["cmd"]
        assert isinstance(docker_cmd, list)
        assert docker_cmd[:3] == ["docker", "run", "--rm"]
        assert "127.0.0.1:8090:8081" in docker_cmd
        assert "--env-file" in docker_cmd
        assert "HOLON_COHERENCE_WEB_PASSWORD=tok" not in docker_cmd
        assert not any("tok" in arg for arg in docker_cmd)
        assert observed["mode"] == 0o600
        assert observed["content"] == "HOLON_COHERENCE_WEB_PASSWORD=tok\n"
        env_file = observed["env_file"]
        assert isinstance(env_file, Path)
        assert not env_file.exists()
        assert "COHERENCE_TOKEN_REDUCTION=0" in docker_cmd
        assert "HOLON_PASSIVE_MONITORING=1" in docker_cmd
        assert docker_cmd[-3:] == ["--web", "--web-port", "8081"]

    def test_launch_detached_failure_reports_ports(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        error = subprocess.CalledProcessError(125, ["docker", "run"])
        monkeypatch.setattr(subprocess, "run", _AlwaysRaises(error))
        with pytest.raises(CommandExit) as exc_info:
            ProxyLifecycle(_config(tmp_path, port=8085)).launch()
        assert exc_info.value.exit_code == 1
        assert "(proxy=8085, web=N/A)" in (exc_info.value.message or "")

    def test_launch_attached_interrupt_stops_container(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(KeyboardInterrupt(), _completed())
        monkeypatch.setattr(subprocess, "run", run)
        ProxyLifecycle(_config(tmp_path, detach=False, container_name="box")).launch()
        assert run.calls[1][0][0] == ["docker", "stop", "box"]

    @pytest.mark.parametrize(("web_port", "tool"), [(None, "mitmdump"), (8081, "mitmweb")])
    def test_serve_in_container_selects_tool(
        self,
        web_port: int | None,
        tool: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        # why: serve_in_container sets HOST_LOCAL_ENV_VAR directly, so prime monkeypatch undo before clearing it
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "")
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        config = ProxyLifecycleConfig(port=8080, web_port=web_port, web_password="tok", host_local_spec="localhost:1")
        config_path = tmp_path / ".mitmproxy" / "config.yaml"
        observed: dict[str, object] = {}

        def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
            observed["cmd"] = list(cmd)
            if config_path.exists():
                observed["dir_mode"] = _mode(config_path.parent)
                observed["file_mode"] = _mode(config_path)
                observed["content"] = config_path.read_text(encoding="utf-8")
            return _completed()

        monkeypatch.setattr(subprocess, "run", fake_run)
        ProxyLifecycle(config).serve_in_container(banner="inspector banner" if web_port else None)
        cmd = observed["cmd"]
        assert isinstance(cmd, list)
        assert cmd[0].endswith(tool)
        assert cmd[cmd.index("-s") + 1].endswith("mitm_addon.py")
        assert os.environ[HOST_LOCAL_ENV_VAR] == "localhost:1"
        assert "web_password=tok" not in cmd
        assert not any("tok" in arg for arg in cmd)
        if web_port is not None:
            assert observed["dir_mode"] == 0o700
            assert observed["file_mode"] == 0o600
            assert observed["content"] == 'web_password: "tok"\n'
        else:
            assert "content" not in observed
        assert not config_path.exists()
        out = capsys.readouterr().out
        assert f"via {tool} on port 8080" in out
        assert "tok" not in out


class TestProxyLifecycleStop:
    def test_clean_removal(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        run = Recorder.returning(_completed())
        monkeypatch.setattr(subprocess, "run", run)
        assert ProxyLifecycle(ProxyLifecycleConfig(container_name="box")).stop() is True
        assert run.calls == [((["docker", "rm", "-f", "box"],), {"capture_output": True, "text": True})]
        assert "box container stopped and removed" in capsys.readouterr().out

    def test_missing_container_is_success(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        res = _completed(returncode=1, stderr="Error: No such container: holon-coherence-proxy")
        monkeypatch.setattr(subprocess, "run", Recorder.returning(res))
        assert ProxyLifecycle().stop() is True
        assert "No active holon-coherence container found" in capsys.readouterr().out

    def test_docker_error_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(
            subprocess, "run", Recorder.returning(_completed(returncode=1, stderr="permission denied\n"))
        )
        assert ProxyLifecycle().stop("other") is False
        assert "Failed to remove container: permission denied" in capsys.readouterr().out

    def test_missing_docker_binary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", _AlwaysRaises(OSError("docker not found")))
        assert ProxyLifecycle().stop() is False


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def test_commands_and_container_do_not_import_proxy_engine() -> None:
    src = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
    files = [*sorted((src / "commands").glob("*.py")), *sorted((src / "container").glob("*.py")), src / "cli.py"]
    offenders = {
        f"{path.relative_to(src)}: {module}"
        for path in files
        for module in _imported_modules(path)
        if module == "holon_coherence.proxy" or module.startswith("holon_coherence.proxy.")
    }
    assert not offenders, sorted(offenders)


class TestProxyLifecycleDelegation:
    def test_ensure_proxy_running_delegates_to_lifecycle_start(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: list[ProxyLifecycleConfig] = []

        def fake_start(self: ProxyLifecycle, recreate_if_mismatch: bool = True) -> bool:
            captured.append(self.config)
            return True

        monkeypatch.setattr(ProxyLifecycle, "start", fake_start)
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )
        assert ensure_proxy_running(port=9100, host_local_spec="localhost:8081", container_name="box") is True
        (config,) = captured
        assert (config.port, config.host_local_spec, config.container_name) == (9100, "localhost:8081", "box")
        assert config.image == "holon-coherence:latest"
        assert config.detach is True
        assert config.world_accessible_mounts is False
        assert config.web_port is None

    def test_wait_for_proxy_ready_delegates_to_lifecycle(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: list[tuple[int, str, float]] = []

        def fake_wait(self: ProxyLifecycle, timeout_seconds: float = 15.0, poll_interval: float = 0.2) -> bool:
            seen.append((self.config.port, self.container_name, timeout_seconds))
            return True

        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", fake_wait)
        assert wait_for_proxy_ready(9101, timeout=3.0, container_name="box") is True
        assert seen == [(9101, "box", 3.0)]

    def test_host_start_prepares_then_launches_with_resolved_ports(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        calls: list[tuple[str, ProxyLifecycleConfig]] = []

        def fake_prepare(self: ProxyLifecycle) -> None:
            calls.append(("prepare", self.config))

        def fake_launch(self: ProxyLifecycle) -> None:
            calls.append(("launch", self.config))

        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.start.resolve_web_password", Recorder.returning("tok"))
        monkeypatch.setattr(ProxyLifecycle, "prepare", fake_prepare)
        monkeypatch.setattr(ProxyLifecycle, "launch", fake_launch)
        main(["start", "--web", "--name", "box", "--passive", "--build"])

        assert [name for name, _ in calls] == ["prepare", "launch"]
        prepared, launched = calls[0][1], calls[1][1]
        assert prepared.web_port is None
        assert (launched.port, launched.web_port, launched.web_password) == (8080, 8081, "tok")
        assert (launched.container_name, launched.detach, launched.passive, launched.rebuild) == (
            "box",
            False,
            True,
            True,
        )

    def test_start_rejects_unusable_local_llm_base(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["start", "--local-llm-base", "localhost:notaport"])
        assert exc_info.value.code == 1
        assert "is not a usable endpoint" in capsys.readouterr().err


class TestLifecycleEnvSettings:
    def test_is_in_container_delegates_to_shared_check(self, monkeypatch: pytest.MonkeyPatch) -> None:
        check = Recorder.returning(True)
        monkeypatch.setattr(f"{LIFECYCLE}.in_container", check)
        assert is_in_container() is True
        assert check.calls == [((), {})]

    def test_is_in_container_follows_marker_and_env_flag(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("holon_coherence.settings.DOCKERENV_PATH", str(tmp_path / ".dockerenv"))
        monkeypatch.setenv("HOLON_IN_CONTAINER", "1")
        assert is_in_container() is True
        monkeypatch.delenv("HOLON_IN_CONTAINER")
        assert is_in_container() is False

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (None, "holon-coherence-proxy"),
            ("box", "box"),
            ("  box  ", "box"),
            ("", "holon-coherence-proxy"),
            ("  ", "holon-coherence-proxy"),
        ],
    )
    def test_get_container_name_reads_settings(
        self, raw: str | None, expected: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if raw is None:
            monkeypatch.delenv("HOLON_CONTAINER_NAME", raising=False)
        else:
            monkeypatch.setenv("HOLON_CONTAINER_NAME", raw)
        assert get_container_name() == expected
        assert get_container_name("explicit") == "explicit"

    @pytest.mark.parametrize(
        ("environ", "expected"),
        [
            ({}, False),
            ({"HOLON_PASSIVE_MONITORING": " Yes "}, True),
            ({"HOLON_PASSIVE_MONITORING": "maybe"}, False),
            ({"COHERENCE_TOKEN_REDUCTION": "OFF"}, True),
            ({"COHERENCE_TOKEN_REDUCTION": "maybe"}, False),
            ({"COHERENCE_TOKEN_REDUCTION": "1", "HOLON_PASSIVE_MONITORING": "0"}, False),
        ],
    )
    def test_is_start_passive_reads_settings(
        self, environ: dict[str, str], expected: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HOLON_PASSIVE_MONITORING", raising=False)
        monkeypatch.delenv("COHERENCE_TOKEN_REDUCTION", raising=False)
        for key, value in environ.items():
            monkeypatch.setenv(key, value)
        assert is_start_passive() is expected
        assert is_start_passive(True) is True

    def test_helpers_use_explicit_settings_instance(self, monkeypatch: pytest.MonkeyPatch) -> None:
        explicit = CoherenceSettings(container_name="explicit-box", passive_monitoring=True)
        monkeypatch.setattr(CoherenceSettings, "from_env", Recorder.returning(explicit))
        assert get_container_name() == "explicit-box"
        assert is_start_passive() is True


class TestDockerfileUserTraversal:
    def test_dockerfile_makes_home_traversable_for_host_uid_mapping(self) -> None:
        dockerfile = Path(__file__).resolve().parents[1] / "Dockerfile"
        content = dockerfile.read_text(encoding="utf-8")
        assert "chmod 0755 /home/mitmproxy" in content
        assert "chmod 1777 /home/mitmproxy/.holon /tmp/wire_logs" in content


def _stub_bound_container(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run: Recorder, host_spec: str, running_model: object
) -> tuple[Recorder, Recorder]:
    stop = Recorder.returning(True)
    model = Recorder.returning(running_model)
    monkeypatch.setenv("HOME", str(tmp_path))
    _stub_fresh_start(monkeypatch, run)
    _stub_docker_ready(monkeypatch, Recorder(True, False, False), Recorder.returning(True))
    monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
    monkeypatch.setattr(f"{LIFECYCLE}.container_host_local_spec", Recorder.returning(host_spec))
    monkeypatch.setattr(f"{LIFECYCLE}.container_local_model", model)
    monkeypatch.setattr(ProxyLifecycle, "stop", stop)
    monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
    return stop, model


def _docker_run_cmd(run: Recorder) -> list[str]:
    return next(call[0][0] for call in run.calls if call[0][0][:2] == ["docker", "run"])


class TestProxyLifecycleLocalModelReconcile:
    def test_same_model_reuses_container(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder()
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model="a"))
        assert lifecycle.start() is False
        assert stop.calls == []
        assert run.calls == []

    @pytest.mark.parametrize(
        ("running_model", "running_label"),
        [("a", "'a'"), ("", "none"), (None, "unknown")],
    )
    def test_other_or_unconfirmed_model_recreates_with_warning(
        self,
        running_model: str | None,
        running_label: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        run = Recorder.returning(_completed())
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081", running_model)
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model="b"))
        assert lifecycle.start() is False
        assert len(stop.calls) == 1
        out = capsys.readouterr().out
        assert f"forwards local model {running_label}; recreating it to forward 'b'" in out
        assert "Other sessions sharing this proxy" in out
        assert "HOLON_LOCAL_MODEL=b" in _docker_run_cmd(run)

    def test_local_run_without_model_reuses_without_reading_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder()
        stop, model = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model=""))
        assert lifecycle.start() is False
        assert stop.calls == []
        assert model.calls == []

    def test_host_recreation_keeps_running_model(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_completed())
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:11434", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model=""))
        assert lifecycle.start() is False
        assert len(stop.calls) == 1
        docker_run = _docker_run_cmd(run)
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434,localhost:8081" in docker_run
        assert "HOLON_LOCAL_MODEL=a" in docker_run

    def test_host_recreation_for_non_local_caller_keeps_running_model(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder.returning(_completed())
        stop, model = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:11434", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081"))
        assert lifecycle.start() is False
        assert len(stop.calls) == 1
        assert len(model.calls) == 1
        assert "HOLON_LOCAL_MODEL=a" in _docker_run_cmd(run)

    def test_model_mismatch_reused_when_recreation_disabled(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder()
        stop, model = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081", "a")
        host_spec = Recorder.returning("localhost:8081")
        monkeypatch.setattr(f"{LIFECYCLE}.container_host_local_spec", host_spec)
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model="b"))
        assert lifecycle.start(recreate_if_mismatch=False) is False
        assert stop.calls == []
        assert host_spec.calls == []
        assert model.calls == []

    @pytest.mark.parametrize("declared_spec", ["localhost:11434", ""])
    def test_model_recreation_keeps_every_running_host(
        self,
        declared_spec: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        run = Recorder.returning(_completed())
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081,localhost:11434", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec=declared_spec, local_model="b"))
        assert lifecycle.start() is False
        assert len(stop.calls) == 1
        docker_run = _docker_run_cmd(run)
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:8081,localhost:11434" in docker_run
        assert "HOLON_LOCAL_MODEL=b" in docker_run
        out = capsys.readouterr().out
        assert "recreating it to forward 'b'" in out
        assert "does not intercept" not in out

    def test_missing_host_and_model_change_join_both_host_sets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = Recorder.returning(_completed())
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:11434", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:8081", local_model="b"))
        assert lifecycle.start() is False
        assert len(stop.calls) == 1
        docker_run = _docker_run_cmd(run)
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434,localhost:8081" in docker_run
        assert "HOLON_LOCAL_MODEL=b" in docker_run
        out = capsys.readouterr().out
        assert "does not intercept localhost:11434, localhost:8081;" in out
        assert "recreating it to forward 'b'" in out

    def test_covered_hosts_with_same_model_reuse_container(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder()
        stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, "localhost:8081,localhost:11434", "a")
        lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec="localhost:11434", local_model="a"))
        assert lifecycle.start() is False
        assert stop.calls == []
        assert run.calls == []


class TestContainerLocalModelProbe:
    @pytest.mark.parametrize(
        ("result", "expected"),
        [
            (_completed(stdout="PATH=/usr/bin\nHOLON_LOCAL_MODEL=qwen-x\n"), "qwen-x"),
            (_completed(stdout="PATH=/usr/bin\n"), ""),
            (_completed(returncode=1, stdout="HOLON_LOCAL_MODEL=stale\n"), None),
            (OSError("docker missing"), None),
            (subprocess.TimeoutExpired(cmd="docker", timeout=5), None),
        ],
    )
    def test_reads_running_container_model(
        self, result: object, expected: str | None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(result))
        assert container_local_model("box") == expected


OLLAMA_SERVER = (LocalTarget("localhost", 11434), LocalTarget("127.0.0.1", 11434), LocalTarget("192.168.2.13", 11434))
LLAMA_SERVER = (LocalTarget("localhost", 8081), LocalTarget("127.0.0.1", 8081))


def _recreated_servers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, running_spec: str, declared_spec: str, **config: object
) -> tuple[tuple[LocalTarget, ...], ...]:
    run = Recorder.returning(_completed())
    stop, _ = _stub_bound_container(monkeypatch, tmp_path, run, running_spec, "")
    lifecycle = ProxyLifecycle(_config(tmp_path, host_local_spec=declared_spec, **config))
    assert lifecycle.start() is False
    assert len(stop.calls) == 1
    prefix = f"{HOST_LOCAL_ENV_VAR}="
    spec = next(arg for arg in _docker_run_cmd(run) if arg.startswith(prefix))[len(prefix) :]
    assert spec == lifecycle.config.host_local_spec
    return decode_declared_servers(spec)


class TestRecreationKeepsDeclaredServersApart:
    @pytest.fixture(autouse=True)
    def _host_addresses(self, monkeypatch: pytest.MonkeyPatch) -> Recorder:
        detect = Recorder.returning(("192.168.2.13",))
        monkeypatch.setattr(f"{LIFECYCLE}.detect_host_addresses", detect)
        return detect

    def test_grouped_running_and_declared_stay_two_servers_in_order(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _host_addresses: Recorder
    ) -> None:
        running = encode_declared_servers((OLLAMA_SERVER,))
        declared = encode_declared_servers((LLAMA_SERVER,))
        assert _recreated_servers(monkeypatch, tmp_path, running, declared) == (OLLAMA_SERVER, LLAMA_SERVER)
        assert _host_addresses.calls == []

    def test_legacy_running_spec_is_regrouped_with_the_host_addresses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _host_addresses: Recorder
    ) -> None:
        running = "localhost:11434,127.0.0.1:11434,192.168.2.13:11434"
        declared = encode_declared_servers((LLAMA_SERVER,))
        assert _recreated_servers(monkeypatch, tmp_path, running, declared) == (OLLAMA_SERVER, LLAMA_SERVER)
        assert len(_host_addresses.calls) == 1

    def test_same_port_declarations_stay_two_servers(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        local = (LocalTarget("localhost", 8080), LocalTarget("127.0.0.1", 8080))
        lan = (LocalTarget("10.0.0.7", 8080),)
        running, declared = encode_declared_servers((local,)), encode_declared_servers((lan,))
        assert _recreated_servers(monkeypatch, tmp_path, running, declared) == (local, lan)

    def test_recreation_banner_names_each_server_by_its_declared_spelling(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        running, declared = encode_declared_servers((OLLAMA_SERVER,)), encode_declared_servers((LLAMA_SERVER,))
        _recreated_servers(monkeypatch, tmp_path, running, declared)
        assert "does not intercept localhost:11434, localhost:8081; recreating it" in capsys.readouterr().out

    def test_repeated_recreation_keeps_groups_without_duplicates(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = encode_declared_servers((OLLAMA_SERVER,))
        declared = encode_declared_servers((LLAMA_SERVER,))
        servers = _recreated_servers(monkeypatch, tmp_path, first, declared)
        third = encode_declared_servers(((LocalTarget("10.0.0.7", 9000),),))
        again = _recreated_servers(monkeypatch, tmp_path, encode_declared_servers(servers), third)
        assert again == (OLLAMA_SERVER, LLAMA_SERVER, (LocalTarget("10.0.0.7", 9000),))

    def test_new_host_address_spelling_joins_the_running_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        moved = (LocalTarget("localhost", 11434), LocalTarget("127.0.0.1", 11434), LocalTarget("192.168.2.99", 11434))
        running, declared = encode_declared_servers((OLLAMA_SERVER,)), encode_declared_servers((moved,))
        servers = _recreated_servers(monkeypatch, tmp_path, running, declared)
        assert servers == ((*OLLAMA_SERVER, LocalTarget("192.168.2.99", 11434)),)
        assert host_local_covered(declared, encode_declared_servers(servers))

    def test_redeclaring_a_server_under_another_spelling_keeps_one_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        respelled = (LocalTarget("::1", 11434), LocalTarget("localhost", 11434))
        running, declared = encode_declared_servers((OLLAMA_SERVER,)), encode_declared_servers((respelled,))
        servers = _recreated_servers(monkeypatch, tmp_path, running, declared)
        assert servers == ((*OLLAMA_SERVER, LocalTarget("::1", 11434)),)

    def test_legacy_running_spec_with_nothing_declared_is_regrouped_on_model_change(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        running = "localhost:11434,127.0.0.1:11434,192.168.2.13:11434"
        assert _recreated_servers(monkeypatch, tmp_path, running, "", local_model="b") == (OLLAMA_SERVER,)

    def test_legacy_running_spec_after_a_host_address_change_keeps_the_former_address_its_own_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{LIFECYCLE}.detect_host_addresses", Recorder.returning(("10.0.0.5",)))
        running = "localhost:11434,127.0.0.1:11434,192.168.2.13:11434"
        moved = tuple(LocalTarget(host, 11434) for host in ("localhost", "127.0.0.1", "::1", "10.0.0.5"))
        servers = _recreated_servers(monkeypatch, tmp_path, running, encode_declared_servers((moved,)))
        assert [set(server) for server in servers] == [set(moved), {LocalTarget("192.168.2.13", 11434)}]

    @pytest.mark.parametrize(
        "order",
        list(itertools.permutations(("localhost:8080", "127.0.0.1:8080", "192.168.2.13:8080", "10.0.0.7:8080"))),
    )
    def test_legacy_running_spec_in_any_order_is_this_machine_once_and_a_remote_server_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: tuple[str, ...]
    ) -> None:
        servers = _recreated_servers(monkeypatch, tmp_path, ",".join(order), "", local_model="b")
        here = {LocalTarget(host, 8080) for host in ("localhost", "127.0.0.1", "192.168.2.13")}
        assert sorted(map(frozenset, servers), key=len) == [{LocalTarget("10.0.0.7", 8080)}, here]

    def test_grouped_running_spec_after_a_host_address_change_keeps_one_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _host_addresses: Recorder
    ) -> None:
        moved = tuple(LocalTarget(host, 11434) for host in ("localhost", "127.0.0.1", "::1", "10.0.0.5"))
        running, declared = encode_declared_servers((OLLAMA_SERVER,)), encode_declared_servers((moved,))
        servers = _recreated_servers(monkeypatch, tmp_path, running, declared)
        assert servers == ((*OLLAMA_SERVER, LocalTarget("::1", 11434), LocalTarget("10.0.0.5", 11434)),)
        assert _host_addresses.calls == []

    def test_legacy_running_spec_keeps_a_named_lan_server_on_a_loopback_port_apart(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        running = "localhost:8080,lanbox:8080"
        servers = _recreated_servers(monkeypatch, tmp_path, running, encode_declared_servers((LLAMA_SERVER,)))
        assert (LocalTarget("lanbox", 8080),) in servers
        assert len(servers) == 3

    @pytest.mark.parametrize(
        "running",
        ["localhost:11434,192.168.5.9:11434", "192.168.5.9:11434,localhost:11434", "localhost:11434,8.8.4.4:11434"],
        ids=["lan-after-loopback", "lan-before-loopback", "public-ip"],
    )
    def test_legacy_comma_list_with_two_servers_stays_two_after_a_host_address_change(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running: str
    ) -> None:
        monkeypatch.setattr(f"{LIFECYCLE}.detect_host_addresses", Recorder.returning(("10.0.0.5",)))
        servers = _recreated_servers(monkeypatch, tmp_path, running, encode_declared_servers((LLAMA_SERVER,)))
        lan = next(target for target in decode_targets(running) if target.host != "localhost")
        assert (lan,) in servers
        assert len(servers) == 3

    @pytest.mark.parametrize("order", ["localhost-first", "hostname-first"])
    def test_recreating_with_localhost_and_own_hostname_keeps_one_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: str
    ) -> None:
        own_host = (LocalTarget("devbox", 11434), LocalTarget("host.docker.internal", 11434))
        first, second = (OLLAMA_SERVER, own_host) if order == "localhost-first" else (own_host, OLLAMA_SERVER)
        running, declared = encode_declared_servers((first,)), encode_declared_servers((second,))
        servers = _recreated_servers(monkeypatch, tmp_path, running, declared)
        assert len(servers) == 1
        assert set(servers[0]) == {*OLLAMA_SERVER, *own_host}
