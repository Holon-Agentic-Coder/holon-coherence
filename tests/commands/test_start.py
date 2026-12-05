from __future__ import annotations

import argparse
from unittest.mock import MagicMock, patch

import pytest

from holon_coherence.commands.start import (
    ensure_proxy_running,
    handle,
    plan_local_llm_route,
    register,
    report_local_llm_route,
)
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings


class TestPlanAndReportLocalLlmRouteSuite:
    def test_plan_local_llm_route_valid(self) -> None:
        with patch("holon_coherence.commands.start.detect_host_addresses", return_value=("192.168.2.13",)):
            route = plan_local_llm_route("localhost:8081")
            assert route is not None
            assert route.target.canonical == "localhost:8081"
            assert route.target.port == 8081

    def test_plan_local_llm_route_invalid(self) -> None:
        assert plan_local_llm_route("localhost:") is None
        assert plan_local_llm_route("localhost:notaport") is None

    def test_report_local_llm_route_reachable(self, capsys: pytest.CaptureFixture[str]) -> None:
        with patch("holon_coherence.commands.start.detect_host_addresses", return_value=("192.168.2.13",)):
            route = plan_local_llm_route("localhost:8081")
            assert route is not None
            dropped = report_local_llm_route(route, reachable=True, detail="ok")
            assert len(dropped) > 0
            captured = capsys.readouterr()
            assert "Removing" in captured.out


class TestEnsureProxyRunningSuite:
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

    def test_ensure_proxy_running_launches_new_container(self) -> None:
        with (
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.container.lifecycle.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=False),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch("subprocess.run", return_value=MagicMock(returncode=0)),
            patch("holon_coherence.container.lifecycle.ProxyLifecycle.wait_until_ready", return_value=True),
        ):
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

    def test_handle_start_dispatch(self) -> None:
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
        with (
            patch("holon_coherence.commands.start.is_in_container", return_value=False),
            patch("holon_coherence.container.lifecycle.check_docker_daemon", return_value=(True, "")),
            patch("holon_coherence.commands.start.is_port_in_use", return_value=False),
            patch("holon_coherence.container.lifecycle.ensure_docker_image"),
            patch("os.makedirs"),
            patch("os.path.exists", return_value=True),
            patch("subprocess.run", return_value=MagicMock(returncode=0)),
        ):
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

    def test_register_delegates_to_coherence_settings(self) -> None:
        parser = argparse.ArgumentParser()
        with patch(
            "holon_coherence.commands.start.CoherenceSettings.from_env",
            return_value=CoherenceSettings(proxy_port=9456, local_llm_base="127.0.0.1:8082"),
        ) as mock_from_env:
            register(parser.add_subparsers(dest="command"))
        mock_from_env.assert_called_once_with()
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
