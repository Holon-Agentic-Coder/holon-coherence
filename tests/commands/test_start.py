from __future__ import annotations

import argparse
import os
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from holon_coherence.cli import main
from holon_coherence.commands.local_llm_route import report_local_llm_route
from holon_coherence.commands.start import (
    ensure_proxy_running,
    handle,
    plan_local_llm_route,
    register,
)
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.host_local import LocalTarget, decode_declared_servers
from holon_coherence.proxy.local_server_selection import choose_local_server, read_server_name
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings
from tests.commands.test_workload_command import UNUSABLE_ENDPOINT_ERRORS, UNUSABLE_ENDPOINTS
from tests.recorder import Recorder


class TestPlanAndReportLocalLlmRouteSuite:
    def test_plan_local_llm_route_valid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "holon_coherence.commands.start.detect_host_addresses", Recorder.returning(("192.168.2.13",))
        )
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        assert route.target.canonical == "localhost:8081"
        assert route.target.port == 8081

    def test_plan_local_llm_route_invalid(self) -> None:
        assert plan_local_llm_route("localhost:") is None
        assert plan_local_llm_route("localhost:notaport") is None

    @pytest.mark.parametrize("endpoint", [value for value, _ in UNUSABLE_ENDPOINTS])
    def test_plan_local_llm_route_refuses_an_ambiguous_value(
        self, endpoint: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        assert plan_local_llm_route(endpoint) is None

    @pytest.mark.parametrize("endpoint", ["host:8081", "localhost:8081 ", "http://localhost:8081/v1"])
    def test_plan_local_llm_route_keeps_an_unambiguous_spelling(
        self, endpoint: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        route = plan_local_llm_route(endpoint)
        assert route is not None
        assert route.target.port == 8081

    def test_report_local_llm_route_reachable(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "holon_coherence.commands.start.detect_host_addresses", Recorder.returning(("192.168.2.13",))
        )
        route = plan_local_llm_route("localhost:8081")
        assert route is not None
        dropped = report_local_llm_route(route, reachable=True, detail="ok")
        assert len(dropped) > 0
        captured = capsys.readouterr()
        assert "Removing" in captured.out
        assert "refused by the proxy" in captured.out
        assert "--local-llm-base" in captured.out
        assert "forwarded to the host unmodified" not in captured.out


class TestEnsureProxyRunningSuite:
    def test_reuse_existing_healthy_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder()
        monkeypatch.setattr("holon_coherence.container.lifecycle.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        started = ensure_proxy_running(port=8080)
        assert started is False
        assert run.calls == []

    def test_ensure_proxy_running_launches_new_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("holon_coherence.container.lifecycle.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_container_running", Recorder.returning(False))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(SimpleNamespace(returncode=0)))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        started = ensure_proxy_running(port=8080)
        assert started is True


class TestStartCommandRegistrationAndDispatch:
    def test_register_and_defaults(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        register(subparsers)

        args = parser.parse_args(["start", "-d", "--port", "8888"])
        assert args.command == "start"
        assert args.detach is True
        assert args.port == 8888
        assert args.handler == handle
        assert getattr(args, "propagates_exit", False) is False

    def test_handle_start_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        args = argparse.Namespace(
            command="start",
            port=8080,
            detach=True,
            image="holon-coherence:latest",
            passive=False,
            build=False,
            local_llm_base=None,
            web=False,
            name=None,
        )
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.container.lifecycle.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.container.lifecycle.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(SimpleNamespace(returncode=0)))
        res = handle(args)
        assert res == 0

    def test_register_defaults_from_env_with_whitespace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", " 9123 ")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "  localhost:11434  ")
        parser = argparse.ArgumentParser()
        register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(["start"])
        assert args.port == 9123
        assert args.local_llm_base == "localhost:11434"

        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "   ")
        parser_blank = argparse.ArgumentParser()
        register(parser_blank.add_subparsers(dest="command"))
        args_blank = parser_blank.parse_args(["start"])
        assert args_blank.local_llm_base is None

    def test_register_delegates_to_coherence_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        parser = argparse.ArgumentParser()
        from_env = Recorder.returning(CoherenceSettings(proxy_port=9456, local_llm_base="127.0.0.1:8082"))
        monkeypatch.setattr(CoherenceSettings, "from_env", from_env)
        register(parser.add_subparsers(dest="command"))
        assert from_env.calls == [((), {})]
        args = parser.parse_args(["start"])
        assert args.port == 9456
        assert args.local_llm_base == "127.0.0.1:8082"

    @pytest.mark.parametrize("raw_port", ["0", "65536", "abc", ""])
    def test_register_invalid_env_port_falls_back_to_default(
        self, raw_port: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", raw_port)
        parser = argparse.ArgumentParser()
        register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(["start"])
        assert args.port == DEFAULT_PROXY_PORT

    @pytest.mark.parametrize("from_env", [False, True], ids=["flag", "env"])
    @pytest.mark.parametrize("unusable", UNUSABLE_ENDPOINT_ERRORS)
    def test_cli_unusable_endpoint_repeats_no_secret(
        self,
        unusable: tuple[str, str, tuple[str, ...]],
        from_env: bool,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        endpoint, error, secrets = unusable
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        if from_env:
            monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        run = Recorder.returning(SimpleNamespace(returncode=0))
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr(subprocess, "run", run)
        with pytest.raises(SystemExit) as exc_info:
            main(["start", *([] if from_env else ["--local-llm-base", endpoint])])
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert f"{error}\n" in captured.err
        for secret in secrets:
            assert secret not in captured.out + captured.err
        assert run.calls == []


class TestStartLocalModelSuite:
    def test_ensure_proxy_running_hands_local_model_to_lifecycle(self, monkeypatch: pytest.MonkeyPatch) -> None:
        configs: list[object] = []

        def capture_start(lifecycle: ProxyLifecycle) -> bool:
            configs.append(lifecycle.config)
            return True

        monkeypatch.setattr(ProxyLifecycle, "start", capture_start)
        assert ensure_proxy_running(port=8080, local_model="qwen-x") is True
        assert [getattr(config, "local_model", None) for config in configs] == ["qwen-x"]

    def test_start_command_never_forwards_local_model(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("HOLON_LOCAL_MODEL", "qwen-x")
        monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
        args = argparse.Namespace(
            command="start",
            port=8080,
            detach=True,
            image="holon-coherence:latest",
            passive=False,
            build=False,
            local_llm_base="localhost:8081",
            web=False,
            name=None,
        )
        run = Recorder.returning(SimpleNamespace(returncode=0))
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr("holon_coherence.container.lifecycle.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.container.lifecycle.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        assert handle(args) == 0
        docker_run = next(call[0][0] for call in run.calls if call[0][0][:2] == ["docker", "run"])
        assert any(token.startswith("HOLON_HOST_LOCAL_HOSTS=") for token in docker_run)
        assert not any("HOLON_LOCAL_MODEL" in token for token in docker_run)


class TestStandaloneStartKeepsRunningServers:
    SERVER_A = "localhost:11434,127.0.0.1:11434;"

    @staticmethod
    def _args(local_llm_base: str | None, build: bool = False) -> argparse.Namespace:
        return argparse.Namespace(
            command="start",
            port=8080,
            detach=True,
            image="holon-coherence:latest",
            passive=False,
            build=build,
            local_llm_base=local_llm_base,
            web=False,
            name=None,
        )

    def _start(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        running_spec: str,
        args: argparse.Namespace,
        env_hosts: str | None = None,
    ) -> tuple[str, Recorder]:
        monkeypatch.setenv("HOME", str(tmp_path))
        if env_hosts is None:
            monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
        else:
            monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", env_hosts)
        run = Recorder.returning(SimpleNamespace(returncode=0))
        inspect = Recorder.returning(running_spec)
        monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr("holon_coherence.container.lifecycle.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", lambda port, **_k: port == 8080)
        monkeypatch.setattr("holon_coherence.commands.start.container_host_local_spec", inspect)
        monkeypatch.setattr("holon_coherence.container.lifecycle.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", run)
        assert handle(args) == 0
        docker_run = next(call[0][0] for call in run.calls if call[0][0][:2] == ["docker", "run"])
        prefix = "HOLON_HOST_LOCAL_HOSTS="
        return next((token[len(prefix) :] for token in docker_run if token.startswith(prefix)), ""), inspect

    @pytest.mark.parametrize("build", [False, True], ids=["start", "start-build"])
    def test_running_server_is_kept_beside_the_new_one_and_announced(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], build: bool
    ) -> None:
        spec, _ = self._start(tmp_path, monkeypatch, self.SERVER_A, self._args("localhost:8081", build))
        servers = decode_declared_servers(spec)
        assert [group[0].canonical for group in servers] == ["localhost:11434", "localhost:8081"]
        assert "Keeping the local server(s) declared by the running proxy: localhost:11434" in capsys.readouterr().out

    def test_running_server_already_declared_is_not_duplicated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        spec, _ = self._start(tmp_path, monkeypatch, self.SERVER_A, self._args("localhost:11434"))
        assert len(decode_declared_servers(spec)) == 1
        assert "Keeping" not in capsys.readouterr().out

    def test_this_machines_host_name_is_declared_with_the_gateway_spelling(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(socket, "gethostname", lambda: "devbox")
        spec, _ = self._start(tmp_path, monkeypatch, "", self._args("devbox:11434"))
        assert decode_declared_servers(spec) == (
            (LocalTarget("devbox", 11434), LocalTarget("host.docker.internal", 11434)),
        )

    def test_env_declared_server_keeps_the_running_ones(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        spec, _ = self._start(tmp_path, monkeypatch, self.SERVER_A, self._args(None), env_hosts="localhost:8081")
        servers = decode_declared_servers(spec)
        assert [group[0].canonical for group in servers] == ["localhost:11434", "localhost:8081"]
        out = capsys.readouterr().out
        assert "Keeping the local server(s) declared by the running proxy: localhost:11434" in out
        assert "Dropping" not in out

    def test_start_without_endpoint_names_every_dropped_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        running = f"{self.SERVER_A}localhost:8081,127.0.0.1:8081;"
        spec, inspect = self._start(tmp_path, monkeypatch, running, self._args(None))
        assert decode_declared_servers(spec) == ()
        assert len(inspect.calls) == 1
        out = capsys.readouterr().out
        assert "Dropping the local server(s) declared by the running proxy: localhost:11434, localhost:8081" in out
        assert "Keeping" not in out

    def test_start_without_endpoint_and_no_running_servers_prints_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._start(tmp_path, monkeypatch, "", self._args(None))
        assert "Dropping" not in capsys.readouterr().out

    def test_no_running_proxy_declares_only_the_new_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        spec, inspect = self._start(tmp_path, monkeypatch, "", self._args("localhost:8081"))
        assert [group[0].canonical for group in decode_declared_servers(spec)] == ["localhost:8081"]
        assert len(inspect.calls) == 1


class TestPortlessEndpoint:
    def test_portless_session_keeps_the_unprefixed_address(self) -> None:
        route = plan_local_llm_route("localhost", detect_addrs_fn=tuple)
        assert route is not None
        assert route.server_path == ""

    def test_single_portless_server_refuses_unnamed_requests(self) -> None:
        servers = decode_declared_servers("localhost;")
        choice = choose_local_server(read_server_name("/v1/chat/completions"), servers)
        assert choice is not None
        assert choice.target is None
        assert choice.status == 421
        assert choice.refusal is not None and "localhost was declared without a port" in choice.refusal

    def test_portless_server_beside_a_named_one_refuses_unnamed_requests(self) -> None:
        servers = decode_declared_servers("localhost;127.0.0.1:8081;")
        choice = choose_local_server(read_server_name("/v1/chat/completions"), servers)
        assert choice is not None
        assert choice.target is None
        assert choice.status == 421
