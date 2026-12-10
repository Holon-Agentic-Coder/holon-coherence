from __future__ import annotations

import argparse
import http.client
import logging
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.docker_ops import handle, handle_status, register, stop_proxy_container
from holon_coherence.commands.endpoints import get_container_mapped_port, get_container_web_token
from holon_coherence.container.docker_probe import check_docker_daemon, is_container_bound_to_port, is_container_running
from holon_coherence.container.image import DOCKER_BUILD_TIMEOUT_SECONDS, ensure_docker_image
from tests.recorder import Recorder

_PRINT_ENDPOINTS = "holon_coherence.commands.endpoints.print_endpoints"


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _not_dockerfile(path: object) -> bool:
    return not str(path).endswith("Dockerfile")


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


class TestDockerDiagnostics:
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
        monkeypatch.setattr(shutil, "which", Recorder.returning("/usr/local/bin/docker"))
        monkeypatch.setattr(subprocess, "run", Recorder(timeout_err))
        ok, err = check_docker_daemon()
        assert ok is False
        assert "timed out" in err


class TestContainerStatusAndPortBinding:
    def test_is_container_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout="true\n")))
        assert is_container_running("test-box") is True

        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(1, stdout="")))
        assert is_container_running("test-box") is False

    def test_is_container_bound_to_port_direct_match(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout="127.0.0.1:8080\n")))
        assert is_container_bound_to_port(8080) is True
        assert is_container_bound_to_port(9090) is False

    def test_is_container_bound_to_port_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        failed_res = _proc(1, stdout="")
        fallback_res = _proc(0, stdout="8080/tcp -> 127.0.0.1:8080\n")
        monkeypatch.setattr(subprocess, "run", Recorder(failed_res, fallback_res))
        assert is_container_bound_to_port(8080) is True

    def test_get_container_mapped_port(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout="127.0.0.1:8080\n")))
        assert get_container_mapped_port("test-box", 8080) == 8080

        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(1, stdout="")))
        assert get_container_mapped_port("test-box", 8080) is None

    def test_get_container_mapped_port_logs_debug_on_timeout_and_bad_output(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        timeout_err = subprocess.TimeoutExpired(cmd=["docker", "port"], timeout=5.0)
        monkeypatch.setattr(subprocess, "run", Recorder(timeout_err))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.endpoints"):
            assert get_container_mapped_port("test-box", 8080) is None
        assert any(r.levelno == logging.DEBUG and "test-box" in r.getMessage() for r in caplog.records)

        caplog.clear()
        bad_port_res = _proc(0, stdout="127.0.0.1:not-a-port\n")
        monkeypatch.setattr(subprocess, "run", Recorder.returning(bad_port_res))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.endpoints"):
            assert get_container_mapped_port("test-box", 8080) is None
        assert any(r.levelno == logging.DEBUG and "not-a-port" in r.getMessage() for r in caplog.records)

    def test_handle_status_logs_debug_on_metrics_url_error_and_invalid_json(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        args = argparse.Namespace(name="test-box")
        endpoints: Any = SimpleNamespace(proxy_port=8080)
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0)))
        monkeypatch.setattr(_PRINT_ENDPOINTS, Recorder.returning(None))
        monkeypatch.setattr(urllib.request, "urlopen", Recorder(urllib.error.URLError("connection refused")))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.docker_ops"):
            ret = handle_status(
                args,
                is_running_fn=lambda _: True,
                resolve_endpoints_fn=lambda *_a, **_kw: endpoints,
            )
        assert ret == 0
        assert any(r.levelno == logging.DEBUG and "connection refused" in r.getMessage() for r in caplog.records)

        caplog.clear()
        bad_resp = _Response(200, b"{not-valid-json")
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0)))
        monkeypatch.setattr(_PRINT_ENDPOINTS, Recorder.returning(None))
        monkeypatch.setattr(urllib.request, "urlopen", Recorder.returning(bad_resp))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.docker_ops"):
            ret = handle_status(
                args,
                is_running_fn=lambda _: True,
                resolve_endpoints_fn=lambda *_a, **_kw: endpoints,
            )
        assert ret == 0
        assert any(
            r.levelno == logging.DEBUG and "Failed to fetch proxy metrics" in r.getMessage() for r in caplog.records
        )

    def test_handle_status_logs_debug_on_http_exception(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        args = argparse.Namespace(name="test-box")
        endpoints: Any = SimpleNamespace(proxy_port=8080)
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0)))
        monkeypatch.setattr(_PRINT_ENDPOINTS, Recorder.returning(None))
        monkeypatch.setattr(urllib.request, "urlopen", Recorder(http.client.BadStatusLine("bad line")))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.docker_ops"):
            ret = handle_status(
                args,
                is_running_fn=lambda _: True,
                resolve_endpoints_fn=lambda *_a, **_kw: endpoints,
            )
        assert ret == 0
        assert any(
            r.levelno == logging.DEBUG and "Failed to fetch proxy metrics" in r.getMessage() for r in caplog.records
        )

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(None, 8080), ("9444", 9444), ("abc", 8080), ("", 8080), ("70000", 8080)],
    )
    def test_handle_status_fallback_port_reads_settings(
        self, raw: str | None, expected: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if raw is None:
            monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        else:
            monkeypatch.setenv("HOLON_PROXY_PORT", raw)
        recorded: list[dict[str, object]] = []

        def resolve_endpoints(*_a: object, **kwargs: object) -> Any:
            recorded.append(kwargs)
            return SimpleNamespace(proxy_port=None)

        urlopen = Recorder(urllib.error.URLError("refused"))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0)))
        monkeypatch.setattr(_PRINT_ENDPOINTS, Recorder.returning(None))
        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        ret = handle_status(
            argparse.Namespace(name="box"),
            is_running_fn=lambda _: True,
            resolve_endpoints_fn=resolve_endpoints,
        )
        assert ret == 0
        assert recorded == [{"fallback_proxy_port": expected}]
        assert urlopen.calls[-1][0][0].full_url == f"http://127.0.0.1:{expected}/holon/api/metrics"

    def test_handle_status_resolved_port_wins_over_env_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9444")
        endpoints: Any = SimpleNamespace(proxy_port=9555)
        urlopen = Recorder(urllib.error.URLError("refused"))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0)))
        monkeypatch.setattr(_PRINT_ENDPOINTS, Recorder.returning(None))
        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        ret = handle_status(
            argparse.Namespace(name="box"),
            is_running_fn=lambda _: True,
            resolve_endpoints_fn=lambda *_a, **_kw: endpoints,
        )
        assert ret == 0
        assert urlopen.calls[-1][0][0].full_url == "http://127.0.0.1:9555/holon/api/metrics"

    def test_get_container_web_token_reads_container_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        env = '["PATH=/usr/bin","HOLON_COHERENCE_WEB_PASSWORD=tok-from-env","OTHER=x"]\n'
        run = Recorder.returning(_proc(0, stdout=env))
        monkeypatch.setattr(subprocess, "run", run)
        assert get_container_web_token("a") == "tok-from-env"
        assert run.calls[-1][0][0] == ["docker", "inspect", "-f", "{{json .Config.Env}}", "a"]
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout='["PATH=/usr/bin"]')))
        assert get_container_web_token("a") is None
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(1, stdout="")))
        assert get_container_web_token("a") is None


class TestEnsureDockerImageOps:
    def test_image_already_exists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert run.calls == [
            (
                (["docker", "image", "inspect", "holon-coherence:latest"],),
                {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL},
            )
        ]

    def test_image_builds_when_rebuild_true(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        ensure_docker_image("holon-coherence:latest", rebuild=True)
        assert len(run.calls) == 1
        cmd = run.calls[-1][0][0]
        assert cmd[:4] == ["docker", "build", "-t", "holon-coherence:latest"]


class TestStopProxyContainerOps:
    def test_stop_container_success(self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        stop_proxy_container("custom-box")
        assert run.calls == [((["docker", "rm", "-f", "custom-box"],), {"capture_output": True, "text": True})]
        assert "custom-box container stopped and removed" in capsys.readouterr().out


class TestDockerOpsRegistrationAndDispatch:
    def test_register_and_defaults(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        parsers = register(subparsers)
        assert len(parsers) == 3

        args_build = parser.parse_args(["build", "--tag", "custom:1.0"])
        assert args_build.command == "build"
        assert args_build.tag == "custom:1.0"
        assert args_build.handler == handle
        assert getattr(args_build, "propagates_exit", False) is False

        args_status = parser.parse_args(["status", "--name", "my-box"])
        assert args_status.command == "status"
        assert args_status.name == "my-box"

        args_logs = parser.parse_args(["logs", "-f", "--name", "my-box"])
        assert args_logs.command == "logs"
        assert args_logs.follow is True
        assert args_logs.name == "my-box"

    def test_handle_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        build = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_build", build)
        assert handle(argparse.Namespace(command="build")) == 0
        assert len(build.calls) == 1

        stop = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_stop", stop)
        assert handle(argparse.Namespace(command="stop")) == 0
        assert len(stop.calls) == 1

        status = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_status", status)
        assert handle(argparse.Namespace(command="status")) == 0
        assert len(status.calls) == 1

        logs = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_logs", logs)
        assert handle(argparse.Namespace(command="logs")) == 0
        assert len(logs.calls) == 1

    def test_handle_build_without_dockerfile_raises_command_exit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder()
        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        monkeypatch.setattr(subprocess, "run", run)
        with pytest.raises(CommandExit) as exc_info:
            handle(argparse.Namespace(command="build", tag="holon-coherence:latest"))
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert message.startswith("Error: Dockerfile not found at ")
        assert message.endswith(f"{os.sep}Dockerfile.")
        assert run.calls == []


class TestEnsureDockerImage:
    def test_image_already_exists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert run.calls == [
            (
                (["docker", "image", "inspect", "holon-coherence:latest"],),
                {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL},
            )
        ]

    def test_image_builds_when_rebuild_true(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        ensure_docker_image("holon-coherence:latest", rebuild=True)
        assert len(run.calls) == 1
        cmd = run.calls[-1][0][0]
        assert cmd[:4] == ["docker", "build", "-t", "holon-coherence:latest"]

    def test_image_pulls_and_ghcr_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(_proc(1), _proc(1), _proc(0), _proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(os.path, "exists", _not_dockerfile)
        ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert len(run.calls) == 4
        pull_call = run.calls[1]
        assert pull_call[0][0] == ["docker", "pull", "holon-coherence:latest"]
        assert pull_call[1].get("stdout") == subprocess.DEVNULL
        assert pull_call[1].get("stderr") == subprocess.DEVNULL

    def test_image_pull_slash_not_prefixed_to_ghcr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(_proc(1), _proc(1))
        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(os.path, "exists", _not_dockerfile)
        with pytest.raises(CommandExit) as exc_info:
            ensure_docker_image("custom-org/custom-img:latest", rebuild=False)
        assert exc_info.value.exit_code == 1
        assert len(run.calls) == 2

    def test_docker_build_timeout_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(
            subprocess,
            "run",
            Recorder(subprocess.TimeoutExpired(cmd=["docker", "build"], timeout=DOCKER_BUILD_TIMEOUT_SECONDS)),
        )
        with pytest.raises(CommandExit) as exc_info:
            ensure_docker_image("holon-coherence:latest", rebuild=True)
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert f"timed out after {DOCKER_BUILD_TIMEOUT_SECONDS}s" in message

    def test_docker_pull_timeout_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os.path, "exists", _not_dockerfile)
        monkeypatch.setattr(
            subprocess,
            "run",
            Recorder(
                _proc(1),
                subprocess.TimeoutExpired(cmd=["docker", "pull"], timeout=DOCKER_BUILD_TIMEOUT_SECONDS),
            ),
        )
        with pytest.raises(CommandExit) as exc_info:
            ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert "timed out" in message

    def test_docker_ghcr_pull_timeout_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os.path, "exists", _not_dockerfile)
        monkeypatch.setattr(
            subprocess,
            "run",
            Recorder(
                _proc(1),
                _proc(1),
                subprocess.TimeoutExpired(cmd=["docker", "pull"], timeout=DOCKER_BUILD_TIMEOUT_SECONDS),
            ),
        )
        with pytest.raises(CommandExit) as exc_info:
            ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert "timed out" in message

    def test_docker_tag_timeout_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os.path, "exists", _not_dockerfile)
        monkeypatch.setattr(
            subprocess,
            "run",
            Recorder(
                _proc(1),
                _proc(1),
                _proc(0),
                subprocess.TimeoutExpired(cmd=["docker", "tag"], timeout=30),
            ),
        )
        with pytest.raises(CommandExit) as exc_info:
            ensure_docker_image("holon-coherence:latest", rebuild=False)
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert "timed out" in message
