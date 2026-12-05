from __future__ import annotations

import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from holon_coherence.commands.docker_ops import (
    check_docker_daemon,
    is_container_bound_to_port,
    is_container_running,
)
from holon_coherence.commands.start import (
    ensure_proxy_running,
)
from holon_coherence.container.lifecycle import ProxyLifecycle
from tests.recorder import Recorder

_LIFECYCLE = "holon_coherence.container.lifecycle"


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _stub_lifecycle(monkeypatch: pytest.MonkeyPatch, *, port_in_use: bool, running: bool) -> None:
    monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder.returning(port_in_use))
    monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(running))


def _stub_ca_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
    monkeypatch.setattr(os.path, "exists", Recorder.returning(True))


class TestDockerDiagnosticsAndPortConflicts:
    def test_docker_cli_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(shutil, "which", Recorder.returning(None))
        ok, err = check_docker_daemon()
        assert ok is False
        assert "Docker CLI is not installed" in err

    def test_docker_daemon_not_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(1))
        monkeypatch.setattr(shutil, "which", Recorder.returning("/usr/local/bin/docker"))
        monkeypatch.setattr(subprocess, "run", run)
        ok, err = check_docker_daemon()
        assert ok is False
        assert "Docker daemon is not running" in err
        assert run.calls == [
            (
                (["docker", "info"],),
                {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 5.0},
            )
        ]

    def test_docker_daemon_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        timeout_err = subprocess.TimeoutExpired(cmd=["docker", "info"], timeout=5.0)
        run = Recorder(timeout_err)
        monkeypatch.setattr(shutil, "which", Recorder.returning("/usr/local/bin/docker"))
        monkeypatch.setattr(subprocess, "run", run)
        ok, err = check_docker_daemon()
        assert ok is False
        assert "timed out" in err
        assert run.calls == [
            (
                (["docker", "info"],),
                {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 5.0},
            )
        ]

    def test_port_conflict_detection_when_container_not_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _stub_lifecycle(monkeypatch, port_in_use=True, running=False)
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1

    def test_reuse_existing_healthy_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder()
        _stub_lifecycle(monkeypatch, port_in_use=True, running=True)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        started = ensure_proxy_running(port=8080)
        assert started is False
        assert run.calls == []

    def test_ensure_proxy_running_launches_new_container_returns_true(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(_proc(0), _proc(0), _proc(0))
        _stub_lifecycle(monkeypatch, port_in_use=False, running=False)
        _stub_ca_dirs(monkeypatch)
        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        started = ensure_proxy_running(port=8080)
        assert started is True
        docker_cmd = run.calls[2][0][0]
        assert "--init" in docker_cmd

    def test_container_already_running_on_different_port_error(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stub_lifecycle(monkeypatch, port_in_use=False, running=True)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(False))
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=9090)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Error: A holon-coherence proxy container is already running on a different port." in captured.err
        assert "Stop it first using 'holon-coherence stop' before launching on port 9090." in captured.err

    def test_container_unresponsive_diagnostic(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        wait = Recorder.returning(False)
        _stub_lifecycle(monkeypatch, port_in_use=False, running=True)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", wait)
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=9090)
        assert exc_info.value.code == 1
        assert wait.calls == [((), {})]
        captured = capsys.readouterr()
        assert (
            "Error: A holon-coherence proxy container is running for port 9090, but is not responding." in captured.err
        )
        assert "Please restart it using 'holon-coherence stop' and retry." in captured.err

    def test_ensure_proxy_running_bound_container_becomes_ready(self, monkeypatch: pytest.MonkeyPatch) -> None:
        wait = Recorder.returning(True)
        _stub_lifecycle(monkeypatch, port_in_use=False, running=True)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", wait)
        result = ensure_proxy_running(port=9090)
        assert result is False
        assert wait.calls == [((), {})]

    def test_port_conflict_when_container_running_on_different_port(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _stub_lifecycle(monkeypatch, port_in_use=True, running=True)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(False))
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1

    def test_is_container_bound_to_port_direct_match(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout="127.0.0.1:8080\n")))
        assert is_container_bound_to_port(8080) is True
        assert is_container_bound_to_port(9090) is False

    def test_is_container_bound_to_port_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        failed_res = _proc(1, stdout="")
        fallback_res = _proc(0, stdout="8080/tcp -> 127.0.0.1:9090\n")
        monkeypatch.setattr(subprocess, "run", Recorder(failed_res, fallback_res))
        assert is_container_bound_to_port(9090) is True

    def test_is_container_bound_to_port_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(1, stdout="")))
        assert is_container_bound_to_port(8080) is False

    def test_is_container_running_timeout_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(subprocess.TimeoutExpired(cmd=["docker"], timeout=5.0)))
        assert is_container_running() is False

    def test_is_container_running_oserror_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(OSError("docker not found")))
        assert is_container_running() is False

    def test_is_container_bound_to_port_primary_timeout_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(subprocess.TimeoutExpired(cmd=["docker", "port"], timeout=5.0)))
        assert is_container_bound_to_port(8080) is False

    def test_is_container_bound_to_port_fallback_timeout_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        failed_res = _proc(1, stdout="")
        monkeypatch.setattr(
            subprocess,
            "run",
            Recorder(failed_res, subprocess.TimeoutExpired(cmd=["docker", "port"], timeout=5.0)),
        )
        assert is_container_bound_to_port(8080) is False

    def test_is_container_bound_to_port_oserror_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(OSError("no docker")))
        assert is_container_bound_to_port(8080) is False

    def test_ensure_proxy_running_timeout_combines_logs(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        logs_res = _proc(0, stdout="out msg\n", stderr="err traceback\n")
        stop = Recorder.returning(None)
        _stub_lifecycle(monkeypatch, port_in_use=False, running=False)
        _stub_ca_dirs(monkeypatch)
        monkeypatch.setattr(subprocess, "run", Recorder(_proc(0), _proc(0), _proc(0), logs_res))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(False))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        assert len(stop.calls) == 1
        captured = capsys.readouterr()
        assert "out msg" in captured.err
        assert "err traceback" in captured.err

    def test_ensure_proxy_running_build_failure(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stub_lifecycle(monkeypatch, port_in_use=False, running=False)
        _stub_ca_dirs(monkeypatch)
        monkeypatch.setattr(subprocess, "run", Recorder(_proc(1), _proc(1)))
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Failed to build Docker image" in captured.err

    def test_ensure_proxy_running_ghcr_pull_failure(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stub_lifecycle(monkeypatch, port_in_use=False, running=False)
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", lambda p: not str(p).endswith("Dockerfile"))
        monkeypatch.setattr(subprocess, "run", Recorder(_proc(1), _proc(1), _proc(1)))
        with pytest.raises(SystemExit) as exc_info:
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Could not find or pull Docker image" in captured.err
