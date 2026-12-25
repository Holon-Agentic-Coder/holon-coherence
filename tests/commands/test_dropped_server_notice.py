from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from holon_coherence.cli import main
from holon_coherence.commands.dropped_server_notice import (
    RunningServerDeclaration,
    announce_dropped_servers,
    dropped_server_names,
    read_running_server_declaration,
)
from holon_coherence.container.docker_run_args import ProxyLifecycleConfig
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR
from tests.recorder import Recorder

_FAKE_DOCKER_SCRIPT = """#!{python}
import json, os, sys
from pathlib import Path

state_path = Path(os.environ["FAKE_DOCKER_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {{"running": False, "env": []}}
args = sys.argv[1:]

if args[:1] == ["info"]:
    sys.exit(0)
if args[:2] == ["image", "inspect"]:
    sys.exit(0)
if args[:2] == ["inspect", "-f"]:
    fmt = args[2]
    if "State.Running" in fmt:
        if state.get("running"):
            print("true")
            sys.exit(0)
        sys.exit(1)
    if "Config.Env" in fmt:
        if state.get("env_unreadable"):
            sys.stderr.write("Error: inspect failed\\n")
            sys.exit(1)
        if not state.get("running"):
            sys.exit(1)
        for line in state.get("env", []):
            print(line)
        sys.exit(0)
if args[:2] == ["rm", "-f"]:
    state["running"] = False
    state["env"] = []
    state["port"] = None
    state_path.write_text(json.dumps(state), encoding="utf-8")
    sys.exit(0)
if args[:1] == ["run"]:
    env_lines = []
    port = None
    i = 1
    while i < len(args):
        if args[i] == "-e" and i + 1 < len(args):
            env_lines.append(args[i + 1])
            i += 2
        elif args[i] == "-p" and i + 1 < len(args):
            mapping = args[i + 1].split(":")
            if len(mapping) >= 2:
                port = int(mapping[1])
            i += 2
        else:
            i += 1
    state["running"] = True
    state["env"] = env_lines
    state["port"] = port
    state["env_unreadable"] = False
    state_path.write_text(json.dumps(state), encoding="utf-8")
    sys.exit(0)
sys.exit(0)
"""


def _install_fake_docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker_path = bin_dir / "docker"
    docker_path.write_text(_FAKE_DOCKER_SCRIPT.format(python=sys.executable), encoding="utf-8")
    docker_path.chmod(docker_path.stat().st_mode | stat.S_IXUSR)
    state_path = tmp_path / "docker-state.json"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state_path))
    monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
    monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
    monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
    monkeypatch.setattr("holon_coherence.commands.start.is_in_container", Recorder.returning(False))
    monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
    return state_path


def _port_busy_from_state(state_path: Path) -> object:
    def fake_in_use(port: int, host: str = "127.0.0.1") -> bool:
        if not state_path.exists():
            return False
        state = json.loads(state_path.read_text(encoding="utf-8"))
        return bool(state.get("running")) and state.get("port") == port

    return fake_in_use


class TestDroppedServerNoticeHelpers:
    def test_dropped_server_names_lists_uncovered_groups(self) -> None:
        running = "localhost:11434,127.0.0.1:11434;localhost:8081,127.0.0.1:8081;"
        assert dropped_server_names(running, "localhost:8081,127.0.0.1:8081;") == ("localhost:11434",)
        assert dropped_server_names(running, "") == ("localhost:11434", "localhost:8081")
        assert dropped_server_names(running, running) == ()

    def test_announce_dropped_servers_handles_absent_and_unreadable(self, capsys: pytest.CaptureFixture[str]) -> None:
        announce_dropped_servers(RunningServerDeclaration(running=False, spec=""), "")
        assert capsys.readouterr().out == ""

        announce_dropped_servers(RunningServerDeclaration(running=True, spec=None), "")
        assert "Could not read the local server(s) declared by the running proxy" in capsys.readouterr().out

    def test_read_running_server_declaration_distinguishes_states(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        assert read_running_server_declaration("box") == RunningServerDeclaration(running=False, spec="")

        state_path.write_text(
            json.dumps({"running": True, "env": [f"{HOST_LOCAL_ENV_VAR}=localhost:11434;"]}), encoding="utf-8"
        )
        assert read_running_server_declaration("box") == RunningServerDeclaration(running=True, spec="localhost:11434;")

        state_path.write_text(json.dumps({"running": True, "env_unreadable": True}), encoding="utf-8")
        assert read_running_server_declaration("box") == RunningServerDeclaration(running=True, spec=None)


class TestStartDroppedServerPaths:
    def test_server_a_then_b_on_busy_port_then_free_requested_port_names_both_dropped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        in_use = _port_busy_from_state(state_path)
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", in_use)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", in_use)

        main(["start", "-d", "--port", "19080", "--local-llm-base", "localhost:11434"])
        capsys.readouterr()

        main(["start", "-d", "--port", "19080", "--local-llm-base", "localhost:18081"])
        out_b = capsys.readouterr().out
        assert "Keeping the local server(s) declared by the running proxy: localhost:11434" in out_b
        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert state["port"] == 19081

        # why: port 19080 is now free because the proxy moved to 19081, yet prepare() removes that proxy
        main(["start", "-d", "--port", "19080"])
        out_drop = capsys.readouterr().out
        assert (
            "Dropping the local server(s) declared by the running proxy: localhost:11434, localhost:18081" in out_drop
        )

    def test_explicit_other_port_names_dropped_servers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        in_use = _port_busy_from_state(state_path)
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", in_use)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", in_use)

        main(["start", "-d", "--port", "19080", "--local-llm-base", "localhost:11434"])
        capsys.readouterr()

        main(["start", "-d", "--port", "19090", "--local-llm-base", "localhost:18081"])
        out = capsys.readouterr().out
        assert "Dropping the local server(s) declared by the running proxy: localhost:11434" in out

    def test_busy_port_without_endpoint_names_dropped_servers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        in_use = _port_busy_from_state(state_path)
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", in_use)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", in_use)

        main(["start", "-d", "--port", "19080", "--local-llm-base", "localhost:11434"])
        capsys.readouterr()

        main(["start", "-d", "--port", "19080"])
        out = capsys.readouterr().out
        assert "Dropping the local server(s) declared by the running proxy: localhost:11434" in out

    def test_unreadable_running_proxy_is_reported_on_start(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        state_path.write_text(json.dumps({"running": True, "port": 19085, "env_unreadable": True}), encoding="utf-8")
        in_use = _port_busy_from_state(state_path)
        monkeypatch.setattr("holon_coherence.commands.start.is_port_in_use", in_use)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", in_use)

        main(["start", "-d", "--port", "19080"])
        out = capsys.readouterr().out
        assert "Could not read the local server(s) declared by the running proxy" in out

    def test_unreadable_running_proxy_is_reported_on_lifecycle_recreation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state_path = _install_fake_docker(tmp_path, monkeypatch)
        state_path.write_text(json.dumps({"running": True, "port": 19080, "env_unreadable": True}), encoding="utf-8")
        in_use = _port_busy_from_state(state_path)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_port_in_use", in_use)
        monkeypatch.setattr("holon_coherence.container.lifecycle.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))

        config = ProxyLifecycleConfig(
            port=19080,
            host_local_spec="localhost:18081;",
            ca_dir=str(tmp_path / "ca"),
            cache_dir=str(tmp_path / "cache"),
            logs_dir=str(tmp_path / "logs"),
        )
        assert ProxyLifecycle(config).start() is False
        out = capsys.readouterr().out
        assert "Could not read the local server(s) declared by the running proxy" in out
