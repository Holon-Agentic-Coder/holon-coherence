from __future__ import annotations

import argparse
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from holon_coherence.commands.start import handle as handle_start
from holon_coherence.container.docker_run_args import ProxyLifecycleConfig
from holon_coherence.container.lifecycle import ProxyLifecycle, ProxyStartAction
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR, decode_declared_servers
from tests.recorder import Recorder

_START = "holon_coherence.commands.start"
_LIFECYCLE = "holon_coherence.container.lifecycle"


@dataclass
class _FakeDockerState:
    running: bool = False
    port: int | None = None
    env: dict[str, str] = field(default_factory=dict)
    fail_env_inspect: bool = False

    def _inspect(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        fmt = cmd[cmd.index("-f") + 1]
        if "State.Running" in fmt:
            return subprocess.CompletedProcess(cmd, 0 if self.running else 1, "true\n" if self.running else "", "")
        if "Config.Env" in fmt:
            if not self.running or self.fail_env_inspect:
                return subprocess.CompletedProcess(cmd, 1, "", "inspect error")
            body = "\n".join(f"{k}={v}" for k, v in self.env.items()) + "\n"
            return subprocess.CompletedProcess(cmd, 0, body, "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def _docker_run(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        self.running = True
        self.env = {}
        for idx, token in enumerate(cmd):
            if token == "-e" and idx + 1 < len(cmd) and "=" in cmd[idx + 1]:
                key, val = cmd[idx + 1].split("=", 1)
                self.env[key] = val
            elif token == "-p" and idx + 1 < len(cmd):
                parts = cmd[idx + 1].split(":")
                if len(parts) == 3:
                    self.port = int(parts[1])
        return subprocess.CompletedProcess(cmd, 0, "cid\n", "")

    def run(self, cmd: list[str], *_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["docker", "inspect"]:
            return self._inspect(cmd)
        if cmd[:2] == ["docker", "rm"]:
            self.running = False
            self.port = None
            self.env = {}
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[:2] == ["docker", "run"]:
            return self._docker_run(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")


def _start_args(port: int = 9090, local_llm_base: str | None = None, name: str | None = None) -> argparse.Namespace:
    return argparse.Namespace(
        command="start",
        port=port,
        detach=True,
        image="holon-coherence:latest",
        passive=False,
        build=False,
        local_llm_base=local_llm_base,
        web=False,
        name=name,
    )


def _wire_fake_docker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: _FakeDockerState) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("HOLON_HOST_LOCAL_HOSTS", "HOLON_LOCAL_LLM_BASE", "HOLON_LOCAL_LLM_ENDPOINT", "HOLON_PROXY_PORT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(f"{_START}.is_in_container", Recorder.returning(False))
    monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))
    monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
    monkeypatch.setattr(f"{_START}.is_port_in_use", lambda port, **_k: state.running and state.port == port)
    monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", lambda port, **_k: state.running and state.port == port)
    monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
    monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
    monkeypatch.setattr(subprocess, "run", state.run)


class TestDroppedServerNotice:
    def test_counterexample_busy_port_then_free_port_names_both_dropped_servers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = _FakeDockerState()
        _wire_fake_docker(monkeypatch, tmp_path, state)

        assert handle_start(_start_args(port=9090, local_llm_base="localhost:11434")) == 0
        assert state.port == 9090
        capsys.readouterr()

        assert handle_start(_start_args(port=9090, local_llm_base="localhost:11435")) == 0
        assert state.port == 9091
        kept_out = capsys.readouterr().out
        assert "Keeping the local server(s) declared by the running proxy: localhost:11434" in kept_out
        assert [g[0].canonical for g in decode_declared_servers(state.env[HOST_LOCAL_ENV_VAR])] == [
            "localhost:11434",
            "localhost:11435",
        ]

        assert handle_start(_start_args(port=9090, local_llm_base=None)) == 0
        assert state.port == 9090
        drop_out = capsys.readouterr().out
        assert (
            "Dropping the local server(s) declared by the running proxy: localhost:11434, localhost:11435" in drop_out
        )
        assert "Keeping" not in drop_out

    def test_busy_port_without_endpoint_names_dropped_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = _FakeDockerState(running=True, port=9090, env={HOST_LOCAL_ENV_VAR: "localhost:11434,127.0.0.1:11434;"})
        _wire_fake_docker(monkeypatch, tmp_path, state)

        assert handle_start(_start_args(port=9090, local_llm_base=None)) == 0
        out = capsys.readouterr().out
        assert "Dropping the local server(s) declared by the running proxy: localhost:11434" in out

    def test_explicit_other_port_names_dropped_server(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = _FakeDockerState(running=True, port=9090, env={HOST_LOCAL_ENV_VAR: "localhost:11434,127.0.0.1:11434;"})
        _wire_fake_docker(monkeypatch, tmp_path, state)

        assert handle_start(_start_args(port=9191, local_llm_base="localhost:11435")) == 0
        assert state.port == 9191
        out = capsys.readouterr().out
        assert "Dropping the local server(s) declared by the running proxy: localhost:11434" in out
        assert "Keeping" not in out

    def test_unreadable_running_container_env_warns_before_replacing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = _FakeDockerState(running=True, port=9090, fail_env_inspect=True)
        _wire_fake_docker(monkeypatch, tmp_path, state)

        assert handle_start(_start_args(port=9191, local_llm_base=None)) == 0
        out = capsys.readouterr().out
        assert "Could not read the local server(s) declared by the running proxy" in out

    def test_no_running_proxy_prints_no_dropping_notice(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = _FakeDockerState(running=False)
        _wire_fake_docker(monkeypatch, tmp_path, state)

        assert handle_start(_start_args(port=9090, local_llm_base=None)) == 0
        out = capsys.readouterr().out
        assert "Dropping" not in out
        assert "Could not read" not in out

    def test_lifecycle_recreation_warns_when_running_env_unreadable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder(True, False, False))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning(""))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_local_model", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(subprocess.CompletedProcess([], 0, "", "")))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))

        lifecycle = ProxyLifecycle(
            ProxyLifecycleConfig(
                port=9191,
                container_name="box",
                host_local_spec="localhost:11434;",
                ca_dir=str(tmp_path / "ca"),
                cache_dir=str(tmp_path / "cache"),
                logs_dir=str(tmp_path / "logs"),
            )
        )
        assert lifecycle.start() is False
        assert lifecycle.last_start_action is ProxyStartAction.RECREATED
        out = capsys.readouterr().out
        assert "Could not read the local server(s) declared by the running proxy 'box'" in out
