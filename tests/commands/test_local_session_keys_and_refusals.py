from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from holon_coherence.ab_testing.scorecard import ABComparisonScorecard
from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.ab_test import handle_ab_test
from holon_coherence.commands.agent_profiles import LOCAL_OPENAI_PLACEHOLDER_KEY
from holon_coherence.commands.agents import run_agent
from holon_coherence.commands.runner import handle_run
from holon_coherence.commands.start import ensure_proxy_running
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.proxy_capability import capability_document
from tests.recorder import Recorder

_AGENTS = "holon_coherence.commands.agents"
_HANDSHAKE = "holon_coherence.commands.local_server_handshake"
_LIFECYCLE = "holon_coherence.container.lifecycle"
_START = "holon_coherence.commands.start"

_CLEARED_ENV_VARS = (
    "HOLON_AGENT_KEY",
    "HOLON_LOCAL_LLM_BASE",
    "HOLON_LOCAL_LLM_ENDPOINT",
    "HOLON_HOST_LOCAL_HOSTS",
    "HOLON_PROXY_PORT",
    "HOLON_CA_CERT",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in _CLEARED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def _install_fake_executable(bin_dir: Path, name: str, out_file: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / name
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib\n"
        f"path = pathlib.Path({str(out_file)!r})\n"
        "records = json.loads(path.read_text('utf-8')) if path.exists() else []\n"
        "records.append(dict(os.environ))\n"
        "path.write_text(json.dumps(records), 'utf-8')\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _ab_args(command: str) -> argparse.Namespace:
    return argparse.Namespace(
        workload_cmd=command,
        trace_file=None,
        baseline=None,
        optimized=None,
        live=False,
        rounds=1,
        fail_under_reduction=None,
        json=True,
    )


class TestCallerOpenAIKeyIsolation:
    CALLER_KEY = "sk-caller-cloud-secret"

    @pytest.mark.parametrize("harness", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-key"], ids=["placeholder", "holon-key"])
    def test_run_replaces_caller_openai_key_on_local_route(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        harness: str,
        holon_key: str | None,
    ) -> None:
        capture = tmp_path / f"{harness}-run.json"
        exe = _install_fake_executable(tmp_path / "bin", harness, capture)
        monkeypatch.setenv("OPENAI_API_KEY", self.CALLER_KEY)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())

        args = argparse.Namespace(cmd=[str(exe), "hi"], proxy_url="http://127.0.0.1:9191", ca_cert=str(tmp_path / "x"))
        assert handle_run(args, env_builder_fn=lambda *_a: {}) == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 1
        env = records[0]
        assert env["OPENAI_BASE_URL"] == "http://127.0.0.1:9191/holon-local/localhost:11434/v1"
        assert env["OPENAI_API_KEY"] == (holon_key or LOCAL_OPENAI_PLACEHOLDER_KEY)
        assert self.CALLER_KEY not in env.values()

    @pytest.mark.parametrize("harness", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-key"], ids=["placeholder", "holon-key"])
    def test_ab_test_replaces_caller_openai_key_on_local_route(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        harness: str,
        holon_key: str | None,
    ) -> None:
        capture = tmp_path / f"{harness}-ab.json"
        exe = _install_fake_executable(tmp_path / "bin", harness, capture)
        monkeypatch.setenv("OPENAI_API_KEY", self.CALLER_KEY)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.setenv("HOLON_PROXY_PORT", "9191")
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr("holon_coherence.commands.runner.build_proxy_env", lambda *_a, **_k: {})
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", lambda *_a, **_k: [])
        scorecard = ABComparisonScorecard(
            total_turns=1, token_reduction_pct=10.0, passed_threshold=True, semantic_parity_verified=True
        )
        monkeypatch.setattr("holon_coherence.commands.ab_test.evaluate_runs", lambda *_a, **_k: scorecard)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())

        assert handle_ab_test(_ab_args(f"{shlex.quote(str(exe))} hi")) == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 2
        for env in records:
            assert env["OPENAI_BASE_URL"] == "http://127.0.0.1:9191/holon-local/localhost:11434/v1"
            assert env["OPENAI_API_KEY"] == (holon_key or LOCAL_OPENAI_PLACEHOLDER_KEY)
            assert self.CALLER_KEY not in env.values()

    @pytest.mark.parametrize("harness", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-key"], ids=["placeholder", "holon-key"])
    def test_agent_command_replaces_caller_openai_key_on_local_route(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        harness: str,
        holon_key: str | None,
    ) -> None:
        capture = tmp_path / f"{harness}-agent.json"
        exe = _install_fake_executable(tmp_path / "bin", harness, capture)
        monkeypatch.setenv("OPENAI_API_KEY", self.CALLER_KEY)
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning(str(exe)))
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", Recorder.returning(False))
        monkeypatch.setattr(f"{_AGENTS}.probe_host_local_reachable", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_AGENTS}.build_proxy_env", lambda *_a, **_k: {})
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))

        assert run_agent(harness, ["hi"], port=9191, local_llm_base="localhost:11434") == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 1
        env = records[0]
        assert env["OPENAI_BASE_URL"] == "http://127.0.0.1:9191/holon-local/localhost:11434/v1"
        assert env["OPENAI_API_KEY"] == (holon_key or LOCAL_OPENAI_PLACEHOLDER_KEY)
        assert self.CALLER_KEY not in env.values()

    @pytest.mark.parametrize("harness", ["codex", "opencode", "pi"])
    def test_cloud_session_keeps_caller_openai_key_without_local_endpoint(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        harness: str,
    ) -> None:
        capture = tmp_path / f"{harness}-cloud.json"
        exe = _install_fake_executable(tmp_path / "bin", harness, capture)
        monkeypatch.setenv("OPENAI_API_KEY", self.CALLER_KEY)
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning(str(exe)))
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", Recorder.returning(False))
        monkeypatch.setattr(f"{_AGENTS}.build_proxy_env", lambda *_a, **_k: {})

        assert run_agent(harness, ["hi"], port=9191) == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 1
        assert records[0]["OPENAI_API_KEY"] == self.CALLER_KEY


class TestUnnameableEndpointRefusal:
    @pytest.mark.parametrize(
        ("endpoint", "forbidden_secrets"),
        [
            ("localhost", ()),
            ("[fd00::5]:8080", ()),
            ("http://alice-secret:hunter2@localhost:11434", ("alice-secret", "hunter2")),
        ],
        ids=["no-port", "non-loopback-ipv6", "userinfo"],
    )
    def test_run_refuses_unnameable_endpoint_before_starting_claude(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        endpoint: str,
        forbidden_secrets: tuple[str, ...],
    ) -> None:
        capture = tmp_path / "claude-run.json"
        exe = _install_fake_executable(tmp_path / "bin", "claude", capture)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-real-secret")

        args = argparse.Namespace(cmd=[str(exe), "-p", "hi"], proxy_url="http://127.0.0.1:9191", ca_cert="ca.pem")
        with pytest.raises(CommandExit) as exc_info:
            handle_run(args, env_builder_fn=lambda *_a: {})

        assert exc_info.value.exit_code == 1
        msg = exc_info.value.message or ""
        assert "Nothing was started and nothing was sent." in msg
        for secret in forbidden_secrets:
            assert secret not in msg
        assert not capture.exists()

    @pytest.mark.parametrize(
        ("endpoint", "forbidden_secrets"),
        [
            ("localhost", ()),
            ("[fd00::5]:8080", ()),
            ("http://alice-secret:hunter2@localhost:11434", ("alice-secret", "hunter2")),
        ],
        ids=["no-port", "non-loopback-ipv6", "userinfo"],
    )
    def test_ab_test_refuses_unnameable_endpoint_before_starting_claude(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        endpoint: str,
        forbidden_secrets: tuple[str, ...],
    ) -> None:
        capture = tmp_path / "claude-ab.json"
        exe = _install_fake_executable(tmp_path / "bin", "claude", capture)
        set_mode = Recorder.returning(True)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        monkeypatch.setenv("HOLON_PROXY_PORT", "9191")
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", set_mode)

        assert handle_ab_test(_ab_args(f"{shlex.quote(str(exe))} -p hi")) == 1

        err = capsys.readouterr().err
        assert "Nothing was started and nothing was sent." in err
        for secret in forbidden_secrets:
            assert secret not in err
        assert set_mode.calls == []
        assert not capture.exists()

    @pytest.mark.parametrize(
        ("endpoint", "expected_name"),
        [("localhost:11434", "localhost:11434"), ("[::1]:11434", "127.0.0.1:11434")],
        ids=["localhost", "loopback-ipv6"],
    )
    def test_run_allows_nameable_endpoints_for_claude(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        endpoint: str,
        expected_name: str,
    ) -> None:
        capture = tmp_path / "claude-ok.json"
        exe = _install_fake_executable(tmp_path / "bin", "claude", capture)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-real-secret")
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())

        args = argparse.Namespace(cmd=[str(exe), "-p", "hi"], proxy_url="http://127.0.0.1:9191", ca_cert="ca.pem")
        assert handle_run(args, env_builder_fn=lambda *_a: {}) == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 1
        assert records[0]["ANTHROPIC_BASE_URL"] == f"http://127.0.0.1:9191/holon-local/{expected_name}"
        assert records[0]["ANTHROPIC_API_KEY"] == "sk-ant-local"


class TestOldProxyActionAndPortFix:
    def test_recreating_old_proxy_says_recreated_and_never_nothing_was_started(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder(True, False, False))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434;"))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_local_model", Recorder.returning(""))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(subprocess.CompletedProcess([], 0, "", "")))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: None)
        monkeypatch.setattr(f"{_HANDSHAKE}.is_port_in_use", lambda _port: True)

        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=9191, host_local_spec="localhost:11435;")

        msg = exc_info.value.message or ""
        assert "the proxy this command recreated" in msg
        assert "nothing was started" not in msg
        assert "holon-coherence start --port 9191 --build" in msg

    def test_reusing_old_proxy_says_nothing_was_started(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434;"))
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: None)
        monkeypatch.setattr(f"{_HANDSHAKE}.is_port_in_use", lambda _port: True)

        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=9191, host_local_spec="localhost:11434;")

        msg = exc_info.value.message or ""
        assert "nothing was started and nothing was sent" in msg
        assert "holon-coherence start --port 9191 --build" in msg

    @staticmethod
    def _wire_fix_docker(monkeypatch: pytest.MonkeyPatch, state: dict[str, object]) -> None:
        def fake_docker_run(cmd: list[str], *_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            if cmd[:2] == ["docker", "rm"]:
                state["running"] = False
                state["port"] = None
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[:2] == ["docker", "run"]:
                state["running"] = True
                port_idx = cmd.index("-p") + 1
                state["port"] = int(cmd[port_idx].split(":")[1])
                return subprocess.CompletedProcess(cmd, 0, "cid\n", "")
            return subprocess.CompletedProcess(cmd, 1 if cmd[:2] == ["docker", "inspect"] else 0, "", "")

        def fake_ensure_image(_image: str, rebuild: bool = False) -> None:
            if rebuild:
                state["supports_names"] = True

        def port_busy(port: int, **_kwargs: object) -> bool:
            return bool(state["running"]) and state["port"] == port

        monkeypatch.setattr(f"{_START}.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", fake_ensure_image)
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        monkeypatch.setattr(f"{_START}.is_port_in_use", port_busy)
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", port_busy)
        monkeypatch.setattr(f"{_HANDSHAKE}.is_port_in_use", port_busy)
        monkeypatch.setattr(
            f"{_HANDSHAKE}.fetch_capability",
            lambda port: capability_document() if (port_busy(port) and state["supports_names"]) else None,
        )
        monkeypatch.setattr(subprocess, "run", fake_docker_run)

    def test_running_the_named_fix_commands_literally_recovers_non_default_port(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        state: dict[str, object] = {"running": True, "port": 9191, "supports_names": False}
        self._wire_fix_docker(monkeypatch, state)

        capture = tmp_path / "claude-fix.json"
        exe = _install_fake_executable(tmp_path / "bin", "claude", capture)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")

        run_args = argparse.Namespace(cmd=[str(exe), "-p", "hi"], proxy_url="http://127.0.0.1:9191", ca_cert="ca.pem")
        with pytest.raises(CommandExit) as exc_info:
            handle_run(run_args, env_builder_fn=lambda *_a: {})

        refusal = exc_info.value.message or ""
        commands = re.findall(r"`(holon-coherence [^`]+)`", refusal)
        assert commands == ["holon-coherence stop", "holon-coherence start --port 9191 --build"]

        for command in commands:
            argv = shlex.split(command)[1:]
            if argv[0] == "start":
                argv.append("-d")
            main(argv)

        assert state["running"] is True
        assert state["port"] == 9191
        assert state["supports_names"] is True
        assert handle_run(run_args, env_builder_fn=lambda *_a: {}) == 0
        assert len(json.loads(capture.read_text("utf-8"))) == 1


class TestRemoteProxyUrlAddressing:
    @pytest.mark.parametrize(
        "proxy_spec",
        [
            ("http://proxy.lan:9191", "http://proxy.lan:9191"),
            ("http://127.0.0.1:9191", "http://127.0.0.1:9191"),
        ],
        ids=["remote-host", "loopback"],
    )
    @pytest.mark.parametrize(
        "harness_spec",
        [
            ("claude", "ANTHROPIC_BASE_URL", ""),
            ("codex", "OPENAI_BASE_URL", "/v1"),
            ("opencode", "OPENAI_BASE_URL", "/v1"),
            ("pi", "OPENAI_BASE_URL", "/v1"),
        ],
    )
    def test_run_propagates_proxy_url_host_and_port_into_agent_base_url(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        proxy_spec: tuple[str, str],
        harness_spec: tuple[str, str, str],
    ) -> None:
        proxy_url, expected_origin = proxy_spec
        harness, var, suffix = harness_spec
        capture = tmp_path / f"{harness}-remote.json"
        exe = _install_fake_executable(tmp_path / "bin", harness, capture)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda *_a, **_k: capability_document())

        args = argparse.Namespace(cmd=[str(exe), "hi"], proxy_url=proxy_url, ca_cert="ca.pem")
        assert handle_run(args, env_builder_fn=lambda *_a: {}) == 0

        records = json.loads(capture.read_text("utf-8"))
        assert len(records) == 1
        assert records[0][var] == f"{expected_origin}/holon-local/localhost:11434{suffix}"
