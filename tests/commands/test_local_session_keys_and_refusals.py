from __future__ import annotations

import json
import os
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agents import run_agent
from holon_coherence.commands.local_server_handshake import old_proxy_refusal
from holon_coherence.commands.start import ensure_proxy_running
from holon_coherence.container.docker_run_args import ProxyLifecycleConfig
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.proxy_capability import capability_document
from tests.recorder import Recorder

_FAKE_AGENT_SCRIPT = """#!{python}
import json, os, sys
from pathlib import Path

log_path = Path(os.environ["FAKE_AGENT_LOG"])
record = {{
    "argv": sys.argv,
    "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY"),
    "OPENAI_BASE_URL": os.environ.get("OPENAI_BASE_URL"),
    "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY"),
    "ANTHROPIC_AUTH_TOKEN": os.environ.get("ANTHROPIC_AUTH_TOKEN"),
    "ANTHROPIC_BASE_URL": os.environ.get("ANTHROPIC_BASE_URL"),
}}
with log_path.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(record) + "\\n")
"""

_CLEAN_ENV_VARS = (
    "HOLON_AGENT_KEY",
    "HOLON_LOCAL_LLM_BASE",
    "HOLON_LOCAL_LLM_ENDPOINT",
    "HOLON_HOST_LOCAL_HOSTS",
    "HOLON_PROXY_PORT",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
)

_HANDSHAKE = "holon_coherence.commands.local_server_handshake"
_AGENTS = "holon_coherence.commands.agents"
_LIFECYCLE = "holon_coherence.container.lifecycle"
_START = "holon_coherence.commands.start"


def _install_fake_agents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in names:
        script = bin_dir / name
        script.write_text(_FAKE_AGENT_SCRIPT.format(python=sys.executable), encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
    log_path = tmp_path / "agent-calls.jsonl"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_AGENT_LOG", str(log_path))
    for var in _CLEAN_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    return log_path


def _read_calls(log_path: Path) -> list[dict[str, object]]:
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


class TestCallerOpenAiKeyIsolation:
    @pytest.mark.parametrize("agent", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-tok"])
    def test_agent_command_replaces_caller_openai_key_on_local_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: str, holon_key: str | None
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, agent)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-caller-secret")
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", Recorder.returning(False))
        monkeypatch.setattr(f"{_AGENTS}.probe_host_local_reachable", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))

        assert run_agent(agent, ["-p", "hi"], port=19080, local_llm_base="localhost:11434") == 0
        (call,) = _read_calls(log_path)
        assert call["OPENAI_API_KEY"] == (holon_key or "sk-local")
        assert call["OPENAI_API_KEY"] != "sk-caller-secret"
        assert call["OPENAI_BASE_URL"] == "http://127.0.0.1:19080/holon-local/localhost:11434/v1"

    @pytest.mark.parametrize("agent", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-tok"])
    def test_run_command_replaces_caller_openai_key_on_local_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: str, holon_key: str | None
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, agent)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-caller-secret")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())

        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--proxy-url", "http://127.0.0.1:19080", "--", agent, "-p", "hi"])
        assert exc_info.value.code == 0
        (call,) = _read_calls(log_path)
        assert call["OPENAI_API_KEY"] == (holon_key or "sk-local")
        assert call["OPENAI_API_KEY"] != "sk-caller-secret"
        assert call["OPENAI_BASE_URL"] == "http://127.0.0.1:19080/holon-local/localhost:11434/v1"

    @pytest.mark.parametrize("agent", ["codex", "opencode", "pi"])
    @pytest.mark.parametrize("holon_key", [None, "holon-local-tok"])
    def test_ab_test_replaces_caller_openai_key_on_local_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: str, holon_key: str | None
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, agent)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-caller-secret")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.setenv("HOLON_PROXY_PORT", "19080")
        if holon_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", holon_key)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", Recorder.returning([]))
        monkeypatch.setattr(
            "holon_coherence.commands.ab_test.evaluate_runs",
            Recorder.returning(
                SimpleNamespace(
                    passed_threshold=True,
                    semantic_parity_verified=True,
                    to_dict=lambda: {},
                )
            ),
        )

        with pytest.raises(SystemExit) as exc_info:
            main(["ab-test", "-c", f"{agent} -p hi", "--json"])
        assert exc_info.value.code == 0
        calls = _read_calls(log_path)
        assert len(calls) == 2
        for call in calls:
            assert call["OPENAI_API_KEY"] == (holon_key or "sk-local")
            assert call["OPENAI_API_KEY"] != "sk-caller-secret"
            assert call["OPENAI_BASE_URL"] == "http://127.0.0.1:19080/holon-local/localhost:11434/v1"

    @pytest.mark.parametrize("agent", ["codex", "opencode", "pi"])
    def test_without_local_endpoint_caller_openai_key_is_preserved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: str
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, agent)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-caller-secret")
        monkeypatch.setenv("HOLON_PROXY_PORT", "19080")
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", Recorder.returning([]))
        monkeypatch.setattr(
            "holon_coherence.commands.ab_test.evaluate_runs",
            Recorder.returning(
                SimpleNamespace(
                    passed_threshold=True,
                    semantic_parity_verified=True,
                    to_dict=lambda: {},
                )
            ),
        )

        assert run_agent(agent, ["-p", "hi"], port=19080) == 0
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--proxy-url", "http://127.0.0.1:19080", "--", agent, "-p", "hi"])
        assert exc_info.value.code == 0
        with pytest.raises(SystemExit) as exc_info:
            main(["ab-test", "-c", f"{agent} -p hi", "--json"])
        assert exc_info.value.code == 0
        calls = _read_calls(log_path)
        assert len(calls) == 4
        assert all(call["OPENAI_API_KEY"] == "sk-caller-secret" for call in calls)
        assert all(call["OPENAI_BASE_URL"] is None for call in calls)


class TestUnnameableEndpointRefusals:
    @pytest.mark.parametrize(
        ("endpoint", "secret"),
        [
            ("localhost", None),
            ("[fd00::5]:19081", None),
            ("user:supersecret@localhost:11434", "supersecret"),
        ],
        ids=["no-port", "non-loopback-ipv6", "userinfo"],
    )
    def test_run_refuses_unnameable_endpoint_before_starting_claude_or_probing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        endpoint: str,
        secret: str | None,
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, "claude")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-cloud-secret")
        probe = Recorder.returning(capability_document())
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", probe)

        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--proxy-url", "http://127.0.0.1:19080", "--", "claude", "-p", "hi"])
        assert exc_info.value.code == 1
        err = capsys.readouterr().err
        assert "Nothing was started and nothing was sent." in err
        assert "holon-coherence run" in err
        if secret:
            assert secret not in err
        assert probe.calls == []
        assert _read_calls(log_path) == []

    @pytest.mark.parametrize(
        ("endpoint", "secret"),
        [
            ("localhost", None),
            ("[fd00::5]:19081", None),
            ("user:supersecret@localhost:11434", "supersecret"),
        ],
        ids=["no-port", "non-loopback-ipv6", "userinfo"],
    )
    def test_ab_test_refuses_unnameable_endpoint_before_starting_claude_or_sending(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        endpoint: str,
        secret: str | None,
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, "claude")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        monkeypatch.setenv("HOLON_PROXY_PORT", "19080")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-cloud-secret")
        set_mode = Recorder.returning(True)
        probe = Recorder.returning(capability_document())
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", set_mode)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", probe)

        with pytest.raises(SystemExit) as exc_info:
            main(["ab-test", "-c", "claude -p hi", "--json"])
        assert exc_info.value.code == 1
        err = capsys.readouterr().err
        assert "Nothing was started and nothing was sent." in err
        assert "holon-coherence ab-test" in err
        if secret:
            assert secret not in err
        assert set_mode.calls == []
        assert probe.calls == []
        assert _read_calls(log_path) == []

    def test_nameable_endpoint_runs_claude_with_named_base_url_and_placeholder_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        log_path = _install_fake_agents(tmp_path, monkeypatch, "claude")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-cloud-secret")
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())

        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--proxy-url", "http://127.0.0.1:19080", "--", "claude", "-p", "hi"])
        assert exc_info.value.code == 0
        (call,) = _read_calls(log_path)
        assert call["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:19080/holon-local/localhost:11434"
        assert call["ANTHROPIC_API_KEY"] == "sk-ant-local"
        assert call["ANTHROPIC_AUTH_TOKEN"] == "sk-ant-local"


class TestOldProxyActionAndPortFix:
    def test_recreating_an_old_proxy_never_claims_nothing_was_started(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", Recorder(True, False, False))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.is_container_bound_to_port", Recorder.returning(True))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_host_local_spec", Recorder.returning("localhost:11434"))
        monkeypatch.setattr(f"{_LIFECYCLE}.container_local_model", Recorder.returning(""))
        monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
        monkeypatch.setattr(f"{_LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        monkeypatch.setattr(ProxyLifecycle, "stop", Recorder.returning(True))
        monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
        monkeypatch.setattr(subprocess, "run", Recorder.returning(SimpleNamespace(returncode=0, stdout="", stderr="")))
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: None)
        monkeypatch.setattr(f"{_HANDSHAKE}.is_port_in_use", Recorder.returning(True))

        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=19090, host_local_spec="localhost:18081;")
        message = exc_info.value.message or ""
        assert message == old_proxy_refusal(19090, action="recreated")
        assert "nothing was started" not in message
        assert "recreated the running proxy container" in message
        assert "holon-coherence start --port 19090 --build" in message

    def test_non_default_port_refusal_fix_command_starts_on_that_port(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: None)
        monkeypatch.setattr(f"{_HANDSHAKE}.is_port_in_use", Recorder.returning(True))

        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running_refusal_check = old_proxy_refusal(19090, action="reused")
            from holon_coherence.commands.local_server_handshake import require_local_server_names

            require_local_server_names(19090, started=False)
        message = exc_info.value.message or ""
        assert message == ensure_proxy_running_refusal_check
        match = re.search(r"`(holon-coherence start[^`]+)`", message)
        assert match is not None
        fix_argv = shlex.split(match.group(1))[1:]
        assert fix_argv == ["start", "--port", "19090", "--build"]

        launched: list[ProxyLifecycleConfig] = []
        monkeypatch.setattr(f"{_START}.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{_START}.require_docker_daemon", Recorder.returning(None))
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr(
            f"{_START}.read_running_server_declaration",
            Recorder.returning(SimpleNamespace(running=False, spec="")),
        )
        monkeypatch.setattr(ProxyLifecycle, "prepare", Recorder.returning(None))
        monkeypatch.setattr(ProxyLifecycle, "launch", lambda self: launched.append(self.config))
        main(fix_argv)
        (config,) = launched
        assert (config.port, config.rebuild) == (19090, True)


class TestProxyUrlHostPropagation:
    @pytest.mark.parametrize(
        "proxy_case",
        [
            ("http://proxy.example.internal:19090", "http://proxy.example.internal:19090"),
            ("http://127.0.0.1:19090", "http://127.0.0.1:19090"),
            ("http://[fd00::1]:19090", "http://[fd00::1]:19090"),
        ],
        ids=["remote-hostname", "loopback", "ipv6-host"],
    )
    @pytest.mark.parametrize(
        "agent_case",
        [
            ("claude", "ANTHROPIC_BASE_URL", "/holon-local/localhost:11434"),
            ("codex", "OPENAI_BASE_URL", "/holon-local/localhost:11434/v1"),
            ("opencode", "OPENAI_BASE_URL", "/holon-local/localhost:11434/v1"),
            ("pi", "OPENAI_BASE_URL", "/holon-local/localhost:11434/v1"),
        ],
    )
    def test_run_propagates_proxy_url_host_and_port_to_agent_base_url(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        proxy_case: tuple[str, str],
        agent_case: tuple[str, str, str],
    ) -> None:
        proxy_url, expected_origin = proxy_case
        agent, url_var, suffix = agent_case
        log_path = _install_fake_agents(tmp_path, monkeypatch, agent)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        monkeypatch.setattr(f"{_HANDSHAKE}.fetch_capability", lambda _port: capability_document())
        monkeypatch.setattr(f"{_HANDSHAKE}._fetch_remote_capability", lambda _host, _port: capability_document())

        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--proxy-url", proxy_url, "--", agent, "-p", "hi"])
        assert exc_info.value.code == 0
        (call,) = _read_calls(log_path)
        assert call[url_var] == f"{expected_origin}{suffix}"
