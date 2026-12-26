from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agents import build_agent_env
from holon_coherence.commands.docker_ops import (
    CONTAINER_NAME,
)
from holon_coherence.commands.local_llm_route import probe_host_local_reachable, report_local_llm_route
from holon_coherence.commands.runner import build_proxy_env, merge_no_proxy_values
from holon_coherence.commands.start import _resolve_start_local_llm, ensure_proxy_running, plan_local_llm_route
from holon_coherence.container.docker_probe import container_host_local_spec, host_local_covered
from holon_coherence.container.docker_run_args import docker_host_alias_args, host_local_container_args
from holon_coherence.container.lifecycle import PORT_RELEASE_TIMEOUT_SECONDS, ProxyLifecycle
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR
from holon_coherence.proxy_capability import capability_document
from tests.recorder import Recorder

_LIFECYCLE = "holon_coherence.container.lifecycle"


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class _FakeClock:
    now: float = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class TestHostLocalContainerWiring:
    def test_add_host_flag_shape(self) -> None:
        assert docker_host_alias_args() == ["--add-host", "host.docker.internal:host-gateway"]

    def test_allow_list_env_flag_shape(self) -> None:
        assert host_local_container_args("localhost:8081") == ["-e", f"{HOST_LOCAL_ENV_VAR}=localhost:8081"]
        assert host_local_container_args("") == []

    def test_docker_run_includes_add_host_and_allow_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(_proc(0), _proc(0), _proc(0))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(False))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )
        assert ensure_proxy_running(port=8080, host_local_spec="localhost:8081") is True

        docker_cmd = run.calls[2][0][0]
        assert "--add-host" in docker_cmd
        assert "host.docker.internal:host-gateway" in docker_cmd
        assert "-e" in docker_cmd
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:8081" in docker_cmd

    def test_start_command_also_adds_host_alias(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(("/tmp/ca.pem", "/tmp/ca.key")))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(subprocess, "run", run)
        main(["start", "-d"])

        docker_cmd = run.calls[-1][0][0]
        assert docker_cmd[:2] == ["docker", "run"]
        assert "host.docker.internal:host-gateway" in docker_cmd

    def test_start_command_forwards_host_local_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "localhost:11434")
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(("/tmp/ca.pem", "/tmp/ca.key")))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(subprocess, "run", run)
        main(["start", "-d"])

        docker_cmd = run.calls[-1][0][0]
        assert f"{HOST_LOCAL_ENV_VAR}=localhost:11434" in docker_cmd
        assert "HOLON_PROXY_PORT=8080" in docker_cmd

    def test_start_command_declares_a_typed_host_address(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "192.168.1.5:11434,10.0.0.7:11434")
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", lambda: ("192.168.1.5",))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(("/tmp/ca.pem", "/tmp/ca.key")))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(subprocess, "run", run)
        main(["start", "-d"])

        docker_cmd = run.calls[-1][0][0]
        declared = f"{HOST_LOCAL_ENV_VAR}=192.168.1.5:11434,host.docker.internal:11434;10.0.0.7:11434;"
        assert declared in docker_cmd

    def test_running_container_env_is_read_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdout = f"HOLON_IN_CONTAINER=1\n{HOST_LOCAL_ENV_VAR}=localhost:8081,127.0.0.1:8081\nPATH=/usr/bin\n"
        monkeypatch.setattr(subprocess, "run", Recorder.returning(_proc(0, stdout=stdout, stderr="")))
        assert container_host_local_spec() == "localhost:8081,127.0.0.1:8081"

    def test_running_container_env_missing_is_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(OSError("docker missing")))
        assert container_host_local_spec() == ""

    def test_coverage_checks(self) -> None:
        assert host_local_covered("", "anything:1") is True
        assert host_local_covered("localhost:8081", "localhost:8081,127.0.0.1:8081") is True
        assert host_local_covered("localhost:8081", "localhost:11434") is False
        assert host_local_covered("localhost:8081", "") is False
        assert host_local_covered("localhost:8081", "localhost") is True

    def test_unfit_running_container_is_recreated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = Recorder.returning(None)
        run = Recorder(_proc(0), _proc(0), _proc(0))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder(True, False, False))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434"))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_local_model", Recorder.returning(""))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )
        assert ensure_proxy_running(port=8080, host_local_spec="localhost:8081") is False
        assert len(stop.calls) == 1
        docker_run_cmd = run.calls[2][0][0]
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

    def test_unfit_running_container_fails_if_port_cannot_be_freed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = Recorder.returning(None)
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434"))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_local_model", Recorder.returning(""))
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        clock = _FakeClock()
        monkeypatch.setattr(f"{_LIFECYCLE}.time", clock)
        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=8080, host_local_spec="localhost:8081")

        assert exc_info.value.exit_code == 1
        assert len(stop.calls) == 1
        message = exc_info.value.message or ""
        assert "could not be freed after stopping container" in message
        assert clock.now >= PORT_RELEASE_TIMEOUT_SECONDS

    def test_build_agent_env_forwards_pruning(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        env = build_agent_env("pi", 8080, drop_no_proxy=("localhost",))
        assert "localhost" not in {entry.strip() for entry in env["NO_PROXY"].split(",")}


class TestProbeHostLocalReachable:
    def test_probe_python3_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        ok, detail = probe_host_local_reachable(8081)
        assert ok is True
        assert detail == ""
        cmd = run.calls[-1][0][0]
        assert cmd[:4] == ["docker", "exec", CONTAINER_NAME, "python3"]

    def test_probe_python3_missing_falls_back_to_python(self, monkeypatch: pytest.MonkeyPatch) -> None:
        missing_proc = _proc(
            127,
            stderr='OCI runtime exec failed: exec: "python3": executable file not found in $PATH',
            stdout="",
        )
        success_proc = _proc(0, stderr="", stdout="")
        run = Recorder(missing_proc, success_proc)
        monkeypatch.setattr(subprocess, "run", run)
        ok, detail = probe_host_local_reachable(8081)
        assert ok is True
        assert detail == ""
        assert len(run.calls) == 2
        assert run.calls[0][0][0][3] == "python3"
        assert run.calls[1][0][0][3] == "python"

    def test_probe_both_interpreters_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        missing_proc = _proc(
            126,
            stderr='OCI runtime exec failed: unable to start container process: exec: "python": not found',
            stdout="",
        )
        run = Recorder.returning(missing_proc)
        monkeypatch.setattr(subprocess, "run", run)
        ok, detail = probe_host_local_reachable(8081)
        assert ok is False
        assert detail == "unreachable"
        assert len(run.calls) == 2

    def test_probe_target_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fail_proc = _proc(
            1,
            stderr="Traceback (most recent call last):\nConnectionRefusedError: [Errno 111] Connection refused\n",
            stdout="",
        )
        run = Recorder.returning(fail_proc)
        monkeypatch.setattr(subprocess, "run", run)
        ok, detail = probe_host_local_reachable(8081)
        assert ok is False
        assert "ConnectionRefusedError" in detail
        assert len(run.calls) == 1

    def test_probe_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(subprocess.TimeoutExpired(cmd="docker", timeout=15.0)))
        ok, detail = probe_host_local_reachable(8081)
        assert ok is False
        assert detail == "probe timed out"

    def test_probe_oserror(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(subprocess, "run", Recorder(OSError("docker daemon not found")))
        ok, detail = probe_host_local_reachable(8081)
        assert ok is False
        assert "docker daemon not found" in detail

    def test_probe_parameterized_container_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder.returning(_proc(0))
        monkeypatch.setattr(subprocess, "run", run)
        ok, _ = probe_host_local_reachable(8081, container_name="custom-container")
        assert ok is True
        assert run.calls[-1][0][0][2] == "custom-container"

    def test_container_gateway_probe_filters_loopback_and_bracket_strips(self) -> None:
        from holon_coherence.commands.local_llm_route import _CONTAINER_GATEWAY_PROBE

        assert "strip('[]')" in _CONTAINER_GATEWAY_PROBE
        assert "127." in _CONTAINER_GATEWAY_PROBE
        assert "::1" in _CONTAINER_GATEWAY_PROBE
        assert "fallback" in _CONTAINER_GATEWAY_PROBE
        assert "gateway name does not resolve" in _CONTAINER_GATEWAY_PROBE
        assert "no non-loopback gateway IP found" in _CONTAINER_GATEWAY_PROBE

    def test_container_gateway_probe_handles_gaierror(self) -> None:
        from holon_coherence.commands.local_llm_route import _CONTAINER_GATEWAY_PROBE

        wrapper = (
            "import sys, socket\n"
            "def _fail(*args, **kwargs):\n"
            "    raise OSError('mock DNS fail')\n"
            "socket.getaddrinfo = _fail\n"
            f"exec({_CONTAINER_GATEWAY_PROBE!r})\n"
        )
        res = subprocess.run([sys.executable, "-c", wrapper, "8081"], capture_output=True, text=True)
        assert res.returncode == 3
        assert "gateway name does not resolve" in res.stderr

    def test_container_gateway_probe_iterates_and_connects(self) -> None:
        from holon_coherence.commands.local_llm_route import _CONTAINER_GATEWAY_PROBE

        wrapper = (
            "import sys, socket\n"
            "mock_infos = [\n"
            "    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.168.65.1', 0)),\n"
            "    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.168.65.2', 0)),\n"
            "]\n"
            "calls = []\n"
            "class _Conn:\n"
            "    def close(self):\n"
            "        return None\n"
            "def mock_conn(addr, timeout=3):\n"
            "    assert timeout == 3\n"
            "    calls.append(addr)\n"
            "    if addr[0] == '192.168.65.1':\n"
            "        raise OSError('Connection refused')\n"
            "    return _Conn()\n"
            "socket.getaddrinfo = lambda *args, **kwargs: mock_infos\n"
            "socket.create_connection = mock_conn\n"
            f"exec({_CONTAINER_GATEWAY_PROBE!r})\n"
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
        assert "refused by the proxy" in captured.out
        assert "--local-llm-base" in captured.out
        assert "forwarded to the host unmodified" not in captured.out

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


def test_resolve_start_local_llm_rejects_unusable_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", lambda: ())
    with pytest.raises(CommandExit) as exc_info:
        _resolve_start_local_llm(SimpleNamespace(local_llm_base="localhost:notaport", port=8080), "")
    assert exc_info.value.exit_code == 1
    assert exc_info.value.message == (
        "Error: --local-llm-base has a value that cannot be read as an address, so it is not a usable endpoint.\n"
        "Expected host:port or a base URL, e.g. localhost:8081, 127.0.0.1:8081, "
        "192.168.2.13:8081, http://localhost:11434/v1."
    )


def test_resolve_start_local_llm_rejects_port_matching_proxy_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", lambda: ())
    with pytest.raises(CommandExit) as exc_info:
        _resolve_start_local_llm(SimpleNamespace(local_llm_base="localhost:8080", port=8080), "")
    assert exc_info.value.exit_code == 1
    assert exc_info.value.message == "Error: --local-llm-base port (8080) cannot be the same as proxy port (8080)."
