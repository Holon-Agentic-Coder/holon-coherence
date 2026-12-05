from __future__ import annotations

import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from holon_coherence.cli import main
from holon_coherence.commands.agents import build_agent_env
from holon_coherence.commands.docker_ops import (
    CONTAINER_NAME,
)
from holon_coherence.commands.runner import build_proxy_env, merge_no_proxy_values
from holon_coherence.commands.start import (
    container_host_local_spec,
    docker_host_alias_args,
    ensure_proxy_running,
    host_local_container_args,
    host_local_covered,
    plan_local_llm_route,
    probe_host_local_reachable,
    report_local_llm_route,
)
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR


class TestHostLocalContainerWiring:
    def test_add_host_flag_shape(self) -> None:
        assert docker_host_alias_args() == ["--add-host", "host.docker.internal:host-gateway"]

    def test_allow_list_env_flag_shape(self) -> None:
        assert host_local_container_args("localhost:8081") == ["-e", f"{HOST_LOCAL_ENV_VAR}=localhost:8081"]
        assert host_local_container_args("") == []

    def test_docker_run_includes_add_host_and_allow_list(self) -> None:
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
            assert ensure_proxy_running(port=8080, host_local_spec="localhost:8081") is True

        docker_cmd = mock_run.call_args_list[2][0][0]
        assert "--add-host" in docker_cmd
        assert "host.docker.internal:host-gateway" in docker_cmd
        assert "-e" in docker_cmd
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:8081" in docker_cmd

    def test_start_command_also_adds_host_alias(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        with (
            patch("holon_coherence.commands.start.is_in_container", return_value=False),
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("os.makedirs"),
            patch("holon_coherence.container.lifecycle.generate_root_ca", return_value=("/tmp/ca.pem", "/tmp/ca.key")),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("subprocess.run") as mock_run,
        ):
            main(["start", "-d"])

        docker_cmd = mock_run.call_args_list[-1][0][0]
        assert docker_cmd[:2] == ["docker", "run"]
        assert "host.docker.internal:host-gateway" in docker_cmd

    def test_start_command_forwards_host_local_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "localhost:11434")
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        with (
            patch("holon_coherence.commands.start.is_in_container", return_value=False),
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.commands.start.is_port_in_use", return_value=False),
            patch("os.makedirs"),
            patch("holon_coherence.container.lifecycle.generate_root_ca", return_value=("/tmp/ca.pem", "/tmp/ca.key")),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("subprocess.run") as mock_run,
        ):
            main(["start", "-d"])

        docker_cmd = mock_run.call_args_list[-1][0][0]
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434" in docker_cmd
        assert "HOLON_PROXY_PORT=8080" in docker_cmd

    def test_running_container_env_is_read_back(self) -> None:
        stdout = f"HOLON_IN_CONTAINER=1\n{HOST_LOCAL_ENV_VAR}=localhost:8081,127.0.0.1:8081\nPATH=/usr/bin\n"
        with patch("subprocess.run", return_value=MagicMock(returncode=0, stdout=stdout, stderr="")):
            assert container_host_local_spec() == "localhost:8081,127.0.0.1:8081"

    def test_running_container_env_missing_is_empty(self) -> None:
        with patch("subprocess.run", side_effect=OSError("docker missing")):
            assert container_host_local_spec() == ""

    def test_coverage_checks(self) -> None:
        assert host_local_covered("", "anything:1") is True
        assert host_local_covered("localhost:8081", "localhost:8081,127.0.0.1:8081") is True
        assert host_local_covered("localhost:8081", "localhost:11434") is False
        assert host_local_covered("localhost:8081", "") is False
        assert host_local_covered("localhost:8081", "localhost") is True

    def test_unfit_running_container_is_recreated(self) -> None:
        succeeded_inspect = MagicMock(returncode=0)
        succeeded_rm = MagicMock(returncode=0)
        succeeded_run = MagicMock(returncode=0)
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", side_effect=[True, False, False]),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=True),
            patch("holon_coherence.container.lifecycle.container_host_local_spec", return_value="localhost:11434"),
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.stop") as mock_stop,
            patch("holon_coherence.commands.start.detect_host_addresses", return_value=()),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch(
                "subprocess.run",
                side_effect=[
                    succeeded_inspect,
                    succeeded_rm,
                    succeeded_run,
                ],
            ) as mock_subproc,
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.wait_until_ready", return_value=True),
        ):
            assert ensure_proxy_running(port=8080, host_local_spec="localhost:8081") is False
        mock_stop.assert_called_once()
        docker_run_cmd = mock_subproc.call_args_list[2][0][0]
        assert "HOLON_HOST_LOCAL_HOSTS=localhost:11434,localhost:8081" in docker_run_cmd
        assert "HOLON_PROXY_PORT=8080" in docker_run_cmd

    def test_merged_no_proxy_keeps_defaults_and_caller_values(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_PROXY", "internal.example")
        merged = merge_no_proxy_values()
        assert "localhost" in merged
        assert "internal.example" in merged

    def test_build_proxy_env_drops_pruned_entries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        env = build_proxy_env("http://127.0.0.1:8080", drop_no_proxy=("localhost", "127.0.0.1", "::1"))
        entries = {entry.strip() for entry in env["NO_PROXY"].split(",") if entry.strip()}
        assert {"localhost", "127.0.0.1", "::1"}.isdisjoint(entries)
        assert {"github.com", "169.254.169.254"} <= entries
        assert env["NO_PROXY"] == env["no_proxy"]

    def test_unfit_running_container_fails_if_port_cannot_be_freed(self, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle.is_container_bound_to_port", return_value=True),
            patch("holon_coherence.container.lifecycle.container_host_local_spec", return_value="localhost:11434"),
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.stop") as mock_stop,
            patch("time.sleep"),
            pytest.raises(SystemExit) as exc_info,
        ):
            ensure_proxy_running(port=8080, host_local_spec="localhost:8081")

        assert exc_info.value.code == 1
        mock_stop.assert_called_once()
        captured = capsys.readouterr()
        assert "could not be freed after stopping container" in captured.err

    def test_build_agent_env_forwards_pruning(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        env = build_agent_env("pi", 8080, drop_no_proxy=("localhost",))
        assert "localhost" not in {entry.strip() for entry in env["NO_PROXY"].split(",")}


class TestProbeHostLocalReachable:
    def test_probe_python3_success(self) -> None:
        with patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run:
            ok, detail = probe_host_local_reachable(8081)
            assert ok is True
            assert detail == ""
            cmd = mock_run.call_args[0][0]
            assert cmd[:4] == ["docker", "exec", CONTAINER_NAME, "python3"]

    def test_probe_python3_missing_falls_back_to_python(self) -> None:
        missing_proc = MagicMock(
            returncode=127,
            stderr='OCI runtime exec failed: exec: "python3": executable file not found in $PATH',
            stdout="",
        )
        success_proc = MagicMock(returncode=0, stderr="", stdout="")
        with patch("subprocess.run", side_effect=[missing_proc, success_proc]) as mock_run:
            ok, detail = probe_host_local_reachable(8081)
            assert ok is True
            assert detail == ""
            assert mock_run.call_count == 2
            assert mock_run.call_args_list[0][0][0][3] == "python3"
            assert mock_run.call_args_list[1][0][0][3] == "python"

    def test_probe_both_interpreters_missing(self) -> None:
        missing_proc = MagicMock(
            returncode=126,
            stderr='OCI runtime exec failed: unable to start container process: exec: "python": not found',
            stdout="",
        )
        with patch("subprocess.run", return_value=missing_proc) as mock_run:
            ok, detail = probe_host_local_reachable(8081)
            assert ok is False
            assert detail == "unreachable"
            assert mock_run.call_count == 2

    def test_probe_target_refused(self) -> None:
        fail_proc = MagicMock(
            returncode=1,
            stderr="Traceback (most recent call last):\nConnectionRefusedError: [Errno 111] Connection refused\n",
            stdout="",
        )
        with patch("subprocess.run", return_value=fail_proc) as mock_run:
            ok, detail = probe_host_local_reachable(8081)
            assert ok is False
            assert "ConnectionRefusedError" in detail
            mock_run.assert_called_once()

    def test_probe_timeout(self) -> None:
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=15.0)):
            ok, detail = probe_host_local_reachable(8081)
            assert ok is False
            assert detail == "probe timed out"

    def test_probe_oserror(self) -> None:
        with patch("subprocess.run", side_effect=OSError("docker daemon not found")):
            ok, detail = probe_host_local_reachable(8081)
            assert ok is False
            assert "docker daemon not found" in detail

    def test_probe_parameterized_container_name(self) -> None:
        with patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run:
            ok, _ = probe_host_local_reachable(8081, container_name="custom-container")
            assert ok is True
            assert mock_run.call_args[0][0][2] == "custom-container"

    def test_container_gateway_probe_filters_loopback_and_bracket_strips(self) -> None:
        from holon_coherence.cli import _CONTAINER_GATEWAY_PROBE

        assert "strip('[]')" in _CONTAINER_GATEWAY_PROBE
        assert "127." in _CONTAINER_GATEWAY_PROBE
        assert "::1" in _CONTAINER_GATEWAY_PROBE
        assert "fallback" in _CONTAINER_GATEWAY_PROBE
        assert "gateway name does not resolve" in _CONTAINER_GATEWAY_PROBE
        assert "no non-loopback gateway IP found" in _CONTAINER_GATEWAY_PROBE

    def test_container_gateway_probe_handles_gaierror(self) -> None:
        from holon_coherence.cli import _CONTAINER_GATEWAY_PROBE

        wrapper = (
            "import sys, unittest.mock as mock\n"
            "with mock.patch('socket.getaddrinfo', side_effect=OSError('mock DNS fail')):\n"
            f"    exec({_CONTAINER_GATEWAY_PROBE!r})\n"
        )
        res = subprocess.run([sys.executable, "-c", wrapper, "8081"], capture_output=True, text=True)
        assert res.returncode == 3
        assert "gateway name does not resolve" in res.stderr

    def test_container_gateway_probe_iterates_and_connects(self) -> None:
        from holon_coherence.cli import _CONTAINER_GATEWAY_PROBE

        wrapper = (
            "import sys, unittest.mock as mock, socket\n"
            "mock_infos = [\n"
            "    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.168.65.1', 0)),\n"
            "    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.168.65.2', 0)),\n"
            "]\n"
            "calls = []\n"
            "def mock_conn(addr, timeout=3):\n"
            "    assert timeout == 3\n"
            "    calls.append(addr)\n"
            "    if addr[0] == '192.168.65.1':\n"
            "        raise OSError('Connection refused')\n"
            "    return mock.MagicMock()\n"
            "with (\n"
            "    mock.patch('socket.getaddrinfo', return_value=mock_infos),\n"
            "    mock.patch('socket.create_connection', side_effect=mock_conn),\n"
            "):\n"
            f"    exec({_CONTAINER_GATEWAY_PROBE!r})\n"
        )
        res = subprocess.run([sys.executable, "-c", wrapper, "8081"], capture_output=True, text=True)
        assert res.returncode == 0


class TestPlanAndReportLocalLlmRoute:
    @pytest.fixture(autouse=True)
    def _mock_host_addrs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", lambda: ("192.168.2.13",))

    def test_plan_local_llm_route_valid_and_invalid(self) -> None:
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        assert route.target.canonical == "localhost:8081"
        assert route.target.port == 8081
        assert "localhost:8081" in route.container_env_value

        route_portless = plan_local_llm_route("localhost")
        assert route_portless is not None
        assert route_portless.target.canonical == "localhost"
        assert route_portless.target.port is None

        assert plan_local_llm_route("localhost:") is None
        assert plan_local_llm_route("localhost:notaport") is None
        assert plan_local_llm_route("://x") is None

    def test_report_local_llm_route_reachable_with_pruning(self, capsys: pytest.CaptureFixture[str]) -> None:
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=True, detail="ok")
        assert len(dropped) > 0
        captured = capsys.readouterr()
        assert "Removing" in captured.out
        assert "is intercepted" in captured.out

    def test_report_local_llm_route_unreachable_with_pruning(self, capsys: pytest.CaptureFixture[str]) -> None:
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=False, detail="connection refused")
        assert dropped == ()
        captured = capsys.readouterr()
        assert "Container cannot reach localhost:8081" in captured.err
        assert "Keeping NO_PROXY as-is" in captured.err
        assert "retained" in captured.err

    def test_report_local_llm_route_unreachable_without_pruning(self, capsys: pytest.CaptureFixture[str]) -> None:
        route = plan_local_llm_route("192.168.2.13:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=False, detail="gateway name does not resolve")
        assert dropped == ()
        captured = capsys.readouterr()
        assert "Container cannot reach 192.168.2.13:8081" in captured.err
        assert "retained" not in captured.err
        assert "already intercepted" not in captured.out

    def test_report_local_llm_route_reachable_without_pruning(self, capsys: pytest.CaptureFixture[str]) -> None:
        route = plan_local_llm_route("192.168.2.13:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=True, detail="ok")
        assert dropped == ()
        captured = capsys.readouterr()
        assert "already intercepted" in captured.out

    def test_report_local_llm_route_wildcard_blocked(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("NO_PROXY", "*")
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=True, detail="ok")
        assert dropped == ()
        captured = capsys.readouterr()
        assert "NO_PROXY contains '*'" in captured.err
