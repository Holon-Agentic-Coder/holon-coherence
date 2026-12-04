from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

from holon_coherence.cli import main
from holon_coherence.commands import docker_ops, stop
from holon_coherence.container.lifecycle import ProxyLifecycle


class _Recorder:
    def __init__(self, *results: object) -> None:
        self._results = list(results)
        self.calls: list[tuple[tuple, dict]] = []

    def __call__(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        if not self._results:
            raise AssertionError(f"unexpected extra call: {args!r} {kwargs!r}")
        result = self._results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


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
        stopper = _Recorder(False)
        assert stop.handle_stop(argparse.Namespace(name="box"), stopper_fn=stopper) == 0
        assert stopper.calls == [(("box",), {})]

    def test_handle_stop_defaults_to_configured_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_CONTAINER_NAME", "env-box")
        lifecycle_stop = _Recorder(True)
        with monkeypatch.context() as m:
            m.setattr(ProxyLifecycle, "stop", staticmethod(lifecycle_stop))
            assert stop.handle(argparse.Namespace(name=None)) == 0
        assert lifecycle_stop.calls == [(("env-box",), {})]

    def test_cli_stop_runs_docker_rm(self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        run = _Recorder(SimpleNamespace(returncode=0))
        with monkeypatch.context() as m:
            m.setattr("subprocess.run", run)
            main(["stop", "--name", "sandbox-custom"])
        assert run.calls == [((["docker", "rm", "-f", "sandbox-custom"],), {"capture_output": True, "text": True})]
        assert "sandbox-custom container stopped and removed" in capsys.readouterr().out

    def test_docker_ops_compatibility_exports(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert docker_ops.handle_stop is stop.handle_stop
        lifecycle_stop = _Recorder(True)
        with monkeypatch.context() as m:
            m.setattr(ProxyLifecycle, "stop", staticmethod(lifecycle_stop))
            assert docker_ops.stop_proxy_container("box") is None
        assert lifecycle_stop.calls == [(("box",), {})]
