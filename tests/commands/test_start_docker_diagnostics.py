from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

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


class TestDockerDiagnosticsAndPortConflicts:
    def test_docker_cli_missing(self) -> None:
        with patch("shutil.which", return_value=None):
            ok, err = check_docker_daemon()
            assert ok is False
            assert "Docker CLI is not installed" in err

    def test_docker_daemon_not_running(self) -> None:
        mock_res = MagicMock()
        mock_res.returncode = 1
        with (
            patch("shutil.which", return_value="/usr/local/bin/docker"),
            patch("subprocess.run", return_value=mock_res) as mock_run,
        ):
            ok, err = check_docker_daemon()
            assert ok is False
            assert "Docker daemon is not running" in err
            mock_run.assert_called_once_with(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
            )

    def test_docker_daemon_timeout(self) -> None:
        timeout_err = subprocess.TimeoutExpired(cmd=["docker", "info"], timeout=5.0)
        with (
            patch("shutil.which", return_value="/usr/local/bin/docker"),
            patch("subprocess.run", side_effect=timeout_err) as mock_run,
        ):
            ok, err = check_docker_daemon()
            assert ok is False
            assert "timed out" in err
            mock_run.assert_called_once_with(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
            )

    def test_port_conflict_detection_when_container_not_running(self) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1

    def test_reuse_existing_healthy_container(self) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=True),
            patch("subprocess.run") as mock_run,
        ):
            started = ensure_proxy_running(port=8080)
            assert started is False
            mock_run.assert_not_called()

    def test_ensure_proxy_running_launches_new_container_returns_true(self) -> None:
        succeeded_inspect = MagicMock(returncode=0)
        succeeded_rm = MagicMock(returncode=0)
        succeeded_run = MagicMock(returncode=0)
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch(
                "subprocess.run",
                side_effect=[
                    succeeded_inspect,
                    succeeded_rm,
                    succeeded_run,
                ],
            ) as mock_run,
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.wait_until_ready", return_value=True),
        ):
            started = ensure_proxy_running(port=8080)
            assert started is True
            docker_cmd = mock_run.call_args_list[2][0][0]
            assert "--init" in docker_cmd

    def test_container_already_running_on_different_port_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=False),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=9090)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Error: A holon-coherence proxy container is already running on a different port." in captured.err
        assert "Stop it first using 'holon-coherence stop' before launching on port 9090." in captured.err

    def test_container_unresponsive_diagnostic(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=True),
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=False) as mock_wait,
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=9090)
        assert exc_info.value.code == 1
        mock_wait.assert_called_once_with()
        captured = capsys.readouterr()
        assert (
            "Error: A holon-coherence proxy container is running for port 9090, but is not responding." in captured.err
        )
        assert "Please restart it using 'holon-coherence stop' and retry." in captured.err

    def test_ensure_proxy_running_bound_container_becomes_ready(self) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=True),
            patch.object(ProxyLifecycle, "wait_until_ready", return_value=True) as mock_wait,
        ):
            result = ensure_proxy_running(port=9090)
        assert result is False
        mock_wait.assert_called_once_with()

    def test_port_conflict_when_container_running_on_different_port(self) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=False),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1

    def test_is_container_bound_to_port_direct_match(self) -> None:
        mock_res = MagicMock()
        mock_res.returncode = 0
        mock_res.stdout = "127.0.0.1:8080\n"
        with patch("subprocess.run", return_value=mock_res):
            assert is_container_bound_to_port(8080) is True
            assert is_container_bound_to_port(9090) is False

    def test_is_container_bound_to_port_fallback(self) -> None:
        failed_res = MagicMock(returncode=1, stdout="")
        fallback_res = MagicMock(returncode=0, stdout="8080/tcp -> 127.0.0.1:9090\n")
        with patch("subprocess.run", side_effect=[failed_res, fallback_res]):
            assert is_container_bound_to_port(9090) is True

    def test_is_container_bound_to_port_failure(self) -> None:
        failed_res = MagicMock(returncode=1, stdout="")
        with patch("subprocess.run", return_value=failed_res):
            assert is_container_bound_to_port(8080) is False

    def test_is_container_running_timeout_returns_false(self) -> None:
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["docker"], timeout=5.0)):
            assert is_container_running() is False

    def test_is_container_running_oserror_returns_false(self) -> None:
        with patch("subprocess.run", side_effect=OSError("docker not found")):
            assert is_container_running() is False

    def test_is_container_bound_to_port_primary_timeout_returns_false(self) -> None:
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["docker", "port"], timeout=5.0)):
            assert is_container_bound_to_port(8080) is False

    def test_is_container_bound_to_port_fallback_timeout_returns_false(self) -> None:
        failed_res = MagicMock(returncode=1, stdout="")
        with patch(
            "subprocess.run",
            side_effect=[failed_res, subprocess.TimeoutExpired(cmd=["docker", "port"], timeout=5.0)],
        ):
            assert is_container_bound_to_port(8080) is False

    def test_is_container_bound_to_port_oserror_returns_false(self) -> None:
        with patch("subprocess.run", side_effect=OSError("no docker")):
            assert is_container_bound_to_port(8080) is False

    def test_ensure_proxy_running_timeout_combines_logs(self, capsys: pytest.CaptureFixture[str]) -> None:
        succeeded_inspect = MagicMock(returncode=0)
        succeeded_rm = MagicMock(returncode=0)
        succeeded_run = MagicMock(returncode=0)
        logs_res = MagicMock(returncode=0, stdout="out msg\n", stderr="err traceback\n")
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch(
                "subprocess.run",
                side_effect=[
                    succeeded_inspect,
                    succeeded_rm,
                    succeeded_run,
                    logs_res,
                ],
            ),
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.wait_until_ready", return_value=False),
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.stop") as mock_stop,
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        mock_stop.assert_called_once()
        captured = capsys.readouterr()
        assert "out msg" in captured.err
        assert "err traceback" in captured.err

    def test_ensure_proxy_running_build_failure(self, capsys: pytest.CaptureFixture[str]) -> None:
        failed_inspect = MagicMock(returncode=1)
        failed_build = MagicMock(returncode=1)
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch(
                "subprocess.run",
                side_effect=[
                    failed_inspect,
                    failed_build,
                ],
            ),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Failed to build Docker image" in captured.err

    def test_ensure_proxy_running_ghcr_pull_failure(self, capsys: pytest.CaptureFixture[str]) -> None:
        failed_inspect = MagicMock(returncode=1)
        failed_primary_pull = MagicMock(returncode=1)
        failed_ghcr_pull = MagicMock(returncode=1)
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            patch("os.makedirs"),
            patch("os.path.exists", side_effect=lambda p: not str(p).endswith("Dockerfile")),
            patch(
                "subprocess.run",
                side_effect=[
                    failed_inspect,
                    failed_primary_pull,
                    failed_ghcr_pull,
                ],
            ),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080)
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Could not find or pull Docker image" in captured.err
