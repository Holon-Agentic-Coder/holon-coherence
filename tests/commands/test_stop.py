from __future__ import annotations

import argparse
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast

import pytest

from holon_coherence.cli import main
from holon_coherence.commands import docker_ops, stop
from holon_coherence.container.lifecycle import ProxyLifecycle
from tests.recorder import Recorder


class TestStopCommand:
    def test_register_and_defaults(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        stop.register(subparsers)
        args = parser.parse_args(["stop", "--name", "my-box"])
        assert args.command == "stop"
        assert args.name == "my-box"
        assert args.handler == stop.handle

    def test_handle_stop_uses_injected_stopper(self) -> None:
        stopper = Recorder(False)
        assert stop.handle_stop(argparse.Namespace(name="box"), stopper_fn=stopper) == 0
        assert stopper.calls == [(("box",), {})]

    def test_handle_stop_defaults_to_configured_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_CONTAINER_NAME", "env-box")
        lifecycle_stop = Recorder(True)
        with monkeypatch.context() as m:
            m.setattr(ProxyLifecycle, "stop", staticmethod(lifecycle_stop))
            assert stop.handle(argparse.Namespace(name=None)) == 0
        assert lifecycle_stop.calls == [(("env-box",), {})]

    def test_cli_stop_runs_docker_rm(self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        run = Recorder(SimpleNamespace(returncode=0))
        with monkeypatch.context() as m:
            m.setattr("subprocess.run", run)
            main(["stop", "--name", "sandbox-custom"])
        assert run.calls == [((["docker", "rm", "-f", "sandbox-custom"],), {"capture_output": True, "text": True})]
        assert "sandbox-custom container stopped and removed" in capsys.readouterr().out

    def test_docker_ops_dispatches_stop_to_the_stop_command(self, monkeypatch: pytest.MonkeyPatch) -> None:
        lifecycle_stop = Recorder(True, True)
        with monkeypatch.context() as m:
            m.setattr(ProxyLifecycle, "stop", staticmethod(lifecycle_stop))
            assert docker_ops.handle(argparse.Namespace(command="stop", name="box")) == 0
            assert cast(Callable[..., object], docker_ops.stop_proxy_container)("other") is None
        assert lifecycle_stop.calls == [(("box",), {}), (("other",), {})]
