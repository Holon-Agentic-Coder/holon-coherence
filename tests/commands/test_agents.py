from __future__ import annotations

import argparse
import contextlib
import io
import os
from collections.abc import Generator
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands import agents as agents_module
from holon_coherence.commands.agent_flags import extract_runner_flags
from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS
from holon_coherence.commands.agents import (
    _resolve_agent_port,
    build_agent_env,
    handle,
    register,
    resolve_agent_binary,
    run_agent,
)
from holon_coherence.commands.ca import CA_ENV_VARS
from holon_coherence.commands.docker_ops import CONTAINER_NAME, stop_proxy_container
from holon_coherence.commands.start import ensure_proxy_running
from holon_coherence.host_local import LocalTarget
from holon_coherence.proxy_capability import capability_document
from holon_coherence.settings import DEFAULT_PROXY_PORT, CoherenceSettings
from tests.commands.test_agy_gateway_route import (
    EXPECTED_GATEWAY_ENV,
    GATEWAY_MODULE,
    HOSTILE_CALLER_ENV,
    KEY_VARIABLES,
    LOCALHOST_8081_SERVER_PATH,
    agy_calls,
    expected_route_env,
    install_fake_agy,
    route_guarded_names,
)
from tests.commands.test_local_model_forwarding import LIFECYCLE, _docker_run_cmds, _fake_host, _local_route_spec
from tests.recorder import Recorder


class TestRunnerFlagsExtractionSuite:
    def test_default_flags(self) -> None:
        flags = extract_runner_flags(["arg1", "arg2"])
        assert flags.ephemeral is False
        assert flags.port is None
        assert flags.agent_args == ["arg1", "arg2"]

    def test_ephemeral_and_port(self) -> None:
        flags = extract_runner_flags(["--ephemeral", "--port", "9090", "main.py"])
        assert flags.ephemeral is True
        assert flags.port == 9090
        assert flags.agent_args == ["main.py"]

    def test_local_llm_base_flag(self) -> None:
        flags = extract_runner_flags(["--local-llm-base=localhost:8081", "-p", "fix issue"])
        assert flags.local_llm_base == "localhost:8081"
        assert flags.agent_args == ["-p", "fix issue"]


class TestAgentBinaryResolutionSuite:
    def test_resolve_existing_binary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("shutil.which", lambda x: f"/usr/local/bin/{x}")
        assert resolve_agent_binary("agy") == "/usr/local/bin/agy"
        assert resolve_agent_binary("claude") == "/usr/local/bin/claude"
        assert resolve_agent_binary("pi") == "/usr/local/bin/pi"


class TestBuildAgentEnvSuite:
    def test_credential_mapping_claude(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-key-123")
        env = build_agent_env("claude", port=8080)
        assert env["ANTHROPIC_API_KEY"] == "secret-key-123"

    def test_credential_mapping_agy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-key-123")
        env = build_agent_env("agy", port=8080)
        assert env["GEMINI_API_KEY"] == "secret-key-123"
        assert env["AGY_USER_TOKEN"] == "secret-key-123"


class TestRunAgentSuite:
    def test_run_agent_missing_binary(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: None)
        code = run_agent("claude", [])
        assert code == 1
        assert "not found on PATH" in capsys.readouterr().err

    def test_run_agent_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = Recorder(None)
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/claude")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", lambda *a, **k: True)
        monkeypatch.setattr("holon_coherence.commands.agents.build_agent_env", lambda *a, **k: {})
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        monkeypatch.setattr("holon_coherence.commands.agents.stop_proxy_container", stop)
        code = run_agent("claude", ["arg1"], ephemeral=True)
        assert code == 0
        assert len(stop.calls) == 1


class TestAgentsRegistrationAndDispatch:
    def test_register_and_defaults(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        parsers = register(subparsers)
        assert len(parsers) == 1 + len(set(SUPPORTED_AGENTS))

        args_run_agent = parser.parse_args(["run-agent", "--port", "9090", "claude", "task.py"])
        assert args_run_agent.command == "run-agent"
        assert args_run_agent.agent == "claude"
        assert args_run_agent.port == 9090
        assert args_run_agent.agent_args == ["task.py"]
        assert args_run_agent.handler == handle
        assert getattr(args_run_agent, "propagates_exit", False) is False

        args_alias = parser.parse_args(["claude", "--port", "9090"])
        assert args_alias.command == "claude"
        assert args_alias.port == 9090
        assert args_alias.handler == handle

    def test_handle_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        args = argparse.Namespace(
            command="run-agent",
            agent="claude",
            agent_args=["arg1"],
            ephemeral=False,
            port=None,
            local_llm_base=None,
            model=None,
        )
        run = Recorder(0)
        monkeypatch.setattr("holon_coherence.commands.agents.run_agent", run)
        res = handle(args)
        assert res == 0
        assert run.calls == [
            (("claude", ["arg1"]), {"ephemeral": False, "port": None, "local_llm_base": None, "model": None})
        ]


class TestExtractRunnerFlags:
    def test_default_flags(self) -> None:
        flags = extract_runner_flags(["arg1", "arg2"])
        assert flags.ephemeral is False
        assert flags.port is None
        assert flags.agent_args == ["arg1", "arg2"]

    def test_ephemeral_flag(self) -> None:
        flags = extract_runner_flags(["--ephemeral", "-p", "hello"])
        assert flags.ephemeral is True
        assert flags.port is None
        assert flags.agent_args == ["-p", "hello"]

    def test_port_flag_separated(self) -> None:
        flags = extract_runner_flags(["--port", "9090", "--model", "flash"])
        assert flags.ephemeral is False
        assert flags.port == 9090
        assert flags.agent_args == ["--model", "flash"]

    def test_port_flag_equals(self) -> None:
        flags = extract_runner_flags(["--port=9090", "--ephemeral", "task.py"])
        assert flags.ephemeral is True
        assert flags.port == 9090
        assert flags.agent_args == ["task.py"]

    def test_double_dash_delimiter(self) -> None:
        flags = extract_runner_flags(["--ephemeral", "--", "--port", "1234"])
        assert flags.ephemeral is True
        assert flags.port is None
        assert flags.agent_args == ["--port", "1234"]

    def test_invalid_port_value(self) -> None:
        with pytest.raises(CommandExit) as exc_info:
            extract_runner_flags(["--port", "abc"])
        assert exc_info.value.exit_code == 1

    def test_missing_port_argument(self) -> None:
        with pytest.raises(CommandExit) as exc_info:
            extract_runner_flags(["--port"])
        assert exc_info.value.exit_code == 1

    def test_missing_port_before_delimiter_exits(self) -> None:
        with pytest.raises(CommandExit) as exc:
            extract_runner_flags(["--port", "--"])
        assert exc.value.exit_code == 1
        assert "Option --port requires an argument." in (exc.value.message or "")

    def test_empty_port_equals_exits(self) -> None:
        with pytest.raises(CommandExit) as exc:
            extract_runner_flags(["--port="])
        assert exc.value.exit_code == 1
        assert "Option --port requires an argument." in (exc.value.message or "")

    @pytest.mark.parametrize("invalid_port", ["0", "70000"])
    def test_port_out_of_range_separated(self, invalid_port: str) -> None:
        with pytest.raises(CommandExit) as exc:
            extract_runner_flags(["--port", invalid_port])
        assert exc.value.exit_code == 1
        message = exc.value.message or ""
        assert f"Error: Port must be between 1 and 65535, got {invalid_port}." in message

    @pytest.mark.parametrize("invalid_port", ["0", "70000"])
    def test_port_out_of_range_equals(self, invalid_port: str) -> None:
        with pytest.raises(CommandExit) as exc:
            extract_runner_flags([f"--port={invalid_port}"])
        assert exc.value.exit_code == 1
        message = exc.value.message or ""
        assert f"Error: Port must be between 1 and 65535, got {invalid_port}." in message

    def test_port_valid_boundary_values(self) -> None:
        assert extract_runner_flags(["--port", "1"]).port == 1
        assert extract_runner_flags(["--port=65535"]).port == 65535


class TestResolveAgentBinary:
    def test_resolve_existing_binary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("shutil.which", lambda x: f"/usr/local/bin/{x}")
        assert resolve_agent_binary("agy") == "/usr/local/bin/agy"
        assert resolve_agent_binary("claude") == "/usr/local/bin/claude"
        assert resolve_agent_binary("codex") == "/usr/local/bin/codex"
        assert resolve_agent_binary("opencode") == "/usr/local/bin/opencode"
        assert resolve_agent_binary("pi") == "/usr/local/bin/pi"

    def test_resolve_antigravity_fallback_for_agy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_which(x: str) -> str | None:
            if x == "antigravity":
                return "/opt/bin/antigravity"
            return None

        monkeypatch.setattr("shutil.which", fake_which)
        assert resolve_agent_binary("agy") == "/opt/bin/antigravity"

    def test_resolve_missing_binary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("shutil.which", lambda *a, **k: None)
        assert resolve_agent_binary("nonexistent-agent") is None


class TestCredentialMappingAndNativeAuth:
    def test_credential_mapping_agy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-test-key-123")
        env = build_agent_env("agy", port=8080)
        assert env["GEMINI_API_KEY"] == "secret-test-key-123"
        assert env["AGY_USER_TOKEN"] == "secret-test-key-123"

    def test_credential_mapping_claude(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-test-key-123")
        env = build_agent_env("claude", port=8080)
        assert env["ANTHROPIC_API_KEY"] == "secret-test-key-123"

    def test_credential_mapping_codex(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-test-key-123")
        env = build_agent_env("codex", port=8080)
        assert env["OPENAI_API_KEY"] == "secret-test-key-123"

    def test_credential_mapping_opencode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-test-key-123")
        env = build_agent_env("opencode", port=8080)
        assert env["OPENCODE_API_KEY"] == "secret-test-key-123"

    def test_credential_mapping_pi(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "secret-test-key-123")
        env = build_agent_env("pi", port=8080)
        assert env["PI_API_KEY"] == "secret-test-key-123"

    def test_native_auth_fallback_when_holon_key_omitted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_AGENT_KEY", raising=False)
        monkeypatch.setenv("EXISTING_HOST_SESSION", "present")

        for agent in SUPPORTED_AGENTS:
            env = build_agent_env(agent, port=8080)
            assert "HOLON_AGENT_KEY" not in env
            assert env.get("EXISTING_HOST_SESSION") == "present"
            if agent == "agy":
                assert "GEMINI_API_KEY" not in env or env["GEMINI_API_KEY"] != "secret-test-key-123"
            elif agent == "claude":
                assert "ANTHROPIC_API_KEY" not in env or env["ANTHROPIC_API_KEY"] != "secret-test-key-123"
            elif agent == "codex":
                assert "OPENAI_API_KEY" not in env or env["OPENAI_API_KEY"] != "secret-test-key-123"
            elif agent == "opencode":
                assert "OPENCODE_API_KEY" not in env or env["OPENCODE_API_KEY"] != "secret-test-key-123"
            elif agent == "pi":
                assert "PI_API_KEY" not in env or env["PI_API_KEY"] != "secret-test-key-123"


class TestProxyLifecycleAndStopCommand:
    def test_daemon_mode_leaves_proxy_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ensure = Recorder(True)
        stop = Recorder()
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/dummy-agent")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        monkeypatch.setattr("holon_coherence.commands.agents.stop_proxy_container", stop)
        code = run_agent("agy", ["-p", "test"], ephemeral=False)
        assert code == 0
        assert len(ensure.calls) == 1
        assert stop.calls == []

    def test_ephemeral_mode_tears_down_proxy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ensure = Recorder(True)
        stop = Recorder(None)
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/dummy-agent")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        monkeypatch.setattr("holon_coherence.commands.agents.stop_proxy_container", stop)
        code = run_agent("agy", ["-p", "test"], ephemeral=True)
        assert code == 0
        assert len(ensure.calls) == 1
        assert len(stop.calls) == 1

    def test_ephemeral_mode_does_not_tear_down_reused_proxy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ensure = Recorder(False)
        stop = Recorder()
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/dummy-agent")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        monkeypatch.setattr("holon_coherence.commands.agents.stop_proxy_container", stop)
        code = run_agent("agy", ["-p", "test"], ephemeral=True)
        assert code == 0
        assert len(ensure.calls) == 1
        assert stop.calls == []

    def test_run_agent_missing_binary_returns_exit_code_1(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: None)
        code = run_agent("agy", [])
        assert code == 1
        captured = capsys.readouterr()
        assert "Agent CLI binary 'agy' not found on PATH" in captured.err

    def test_run_agent_rejects_unknown_option(self) -> None:
        with pytest.raises(TypeError, match="resolve_bin_fn"):
            run_agent("agy", [], resolve_bin_fn=lambda _name: None)  # type: ignore[call-arg]

    def test_run_agent_invalid_port_returns_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert run_agent("agy", [], port=0) == 1
        captured = capsys.readouterr()
        assert "Error: Port must be between 1 and 65535, got 0." in captured.err

        assert run_agent("agy", [], port=70000) == 1
        captured = capsys.readouterr()
        assert "Error: Port must be between 1 and 65535, got 70000." in captured.err

        assert run_agent("agy", [], port=-1) == 1
        captured = capsys.readouterr()
        assert "Error: Port must be between 1 and 65535, got -1." in captured.err

    def test_stop_proxy_container_invokes_docker_rm(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder(SimpleNamespace(returncode=0, stderr=""))
        monkeypatch.setattr("subprocess.run", run)
        stop_proxy_container()
        assert run.calls == [((["docker", "rm", "-f", CONTAINER_NAME],), {"capture_output": True, "text": True})]
        captured = capsys.readouterr()
        assert "✅ holon-coherence container stopped and removed." in captured.out

    def test_stop_proxy_container_failure(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = SimpleNamespace(returncode=1, stderr="daemon is not running")
        monkeypatch.setattr("subprocess.run", lambda *a, **k: result)
        stop_proxy_container()
        captured = capsys.readouterr()
        assert "⚠️  Failed to remove container: daemon is not running" in captured.out

    def test_stop_proxy_container_no_such_container(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = SimpleNamespace(
            returncode=1, stderr="Error response from daemon: No such container: holon-coherence\n"
        )
        monkeypatch.setattr("subprocess.run", lambda *a, **k: result)
        stop_proxy_container()
        captured = capsys.readouterr()
        assert "✅ No active holon-coherence container found." in captured.out
        assert "Failed to remove container" not in captured.out

    def test_stop_proxy_container_suppresses_os_error(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("subprocess.run", Recorder(FileNotFoundError("docker not found")))
        stop_proxy_container()
        captured = capsys.readouterr()
        assert "⚠️  Failed to remove container: docker not found" in captured.out


class TestLocalLlmRunnerFlagsAndEnvs:
    def test_extract_runner_flags_model(self) -> None:
        flags = extract_runner_flags(["--model", "qwen2.5-coder", "run.py"])
        assert flags.model == "qwen2.5-coder"
        assert "--model" in flags.agent_args
        assert "qwen2.5-coder" in flags.agent_args
        assert "run.py" in flags.agent_args

    def test_extract_runner_flags_local_llm_endpoint(self) -> None:
        flags = extract_runner_flags(["--local-llm-endpoint", "localhost:11434", "task.py"])
        assert flags.local_llm_base == "localhost:11434"
        assert flags.agent_args == ["task.py"]

    def test_build_agent_env_claude_local(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "test-claude-key")
        monkeypatch.delenv("USER", raising=False)
        env = build_agent_env("claude", port=8080, model="claude-3-5-sonnet", local_llm_base="localhost:8081")
        assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080"
        assert env["ANTHROPIC_AUTH_TOKEN"] == "test-claude-key"
        assert env["ANTHROPIC_API_KEY"] == "test-claude-key"
        assert env["ANTHROPIC_MODEL"] == "claude-3-5-sonnet"
        assert env["ANTHROPIC_DISABLE_TELEMETRY"] == "1"
        assert env["CLAUDE_SUPPRESS_FALLBACK"] == "1"
        assert env["USER"] == "holon"

    def test_build_agent_env_agy_local_gateway_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_AGENT_KEY", "test-agy-key")
        monkeypatch.delenv("USER", raising=False)
        env = build_agent_env("agy", port=8080, model="gemini-flash", local_llm_base="localhost:11434")
        assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
        assert "GOOGLE_GEMINI_BASE_URL" not in env
        assert env["AGY_MODEL"] == "gemini-flash"
        assert env["GEMINI_API_KEY"] == "test-agy-key"
        assert env["AGY_USER_TOKEN"] == "test-agy-key"
        assert env["USER"] == "holon"

    def test_build_agent_env_agy_local_dummy_credentials(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_AGENT_KEY", raising=False)
        monkeypatch.delenv("USER", raising=False)
        env = build_agent_env("agy", port=8080, model="gemini-flash", local_llm_base="localhost:11434")
        assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
        assert env["GEMINI_API_KEY"] == "dummy-local-key"
        assert env["AGY_USER_TOKEN"] == "dummy-local-key"
        assert env["USER"] == "holon"

    def test_build_agent_env_cloud_preservation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.setenv("HOLON_AGENT_KEY", "test-key")
        # why: when local_llm_base is None, cloud agents must keep native endpoints instead of local-LLM override vars
        claude_env = build_agent_env("claude", port=8080)
        assert "ANTHROPIC_BASE_URL" not in claude_env
        assert "CLAUDE_SUPPRESS_FALLBACK" not in claude_env

        agy_env = build_agent_env("agy", port=8080)
        assert "AGY_GATEWAY_URL" not in agy_env
        assert "AGY_MODEL" not in agy_env


class TestAgentsCoherenceSettingsResolution:
    def test_run_agent_resolves_proxy_port_via_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        from_env_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def fake_from_env(*args: object, **kwargs: object) -> CoherenceSettings:
            from_env_calls.append((args, kwargs))
            return CoherenceSettings(proxy_port=9191)

        ensure = Recorder(False)
        monkeypatch.setattr("holon_coherence.commands.agents.CoherenceSettings.from_env", staticmethod(fake_from_env))
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/claude")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.build_agent_env", lambda *a, **k: {})
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        code = run_agent("claude", [])
        assert code == 0
        assert ensure.calls == [((), {"port": 9191, "host_local_spec": ""})]
        assert len(from_env_calls) >= 1

    @pytest.mark.parametrize("raw_port", ["0", "70000", "abc"])
    def test_run_agent_invalid_env_port_fallback_warns(
        self, raw_port: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", raw_port)
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        ensure = Recorder(False)
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/claude")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.build_agent_env", lambda *a, **k: {})
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        code = run_agent("claude", [])
        assert code == 0
        assert ensure.calls == [((), {"port": DEFAULT_PROXY_PORT, "host_local_spec": ""})]
        err = capsys.readouterr().err
        assert f"Invalid HOLON_PROXY_PORT '{raw_port}', falling back to {DEFAULT_PROXY_PORT}." in err

    @pytest.mark.parametrize("raw_port", ["0", "70000", "abc"])
    def test_resolve_agent_port_invalid_env_warns_exact_text(
        self, raw_port: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", raw_port)
        assert _resolve_agent_port(None) == DEFAULT_PROXY_PORT
        expected = f"⚠️  Invalid HOLON_PROXY_PORT '{raw_port}', falling back to {DEFAULT_PROXY_PORT}."
        assert expected in capsys.readouterr().err

    def test_resolve_agent_port_valid_unset_and_explicit_are_silent(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9090")
        assert _resolve_agent_port(None) == 9090
        assert _resolve_agent_port(7000) == 7000
        monkeypatch.delenv("HOLON_PROXY_PORT")
        assert _resolve_agent_port(None) == DEFAULT_PROXY_PORT
        assert capsys.readouterr().err == ""

    def test_resolve_agent_port_warns_with_trimmed_raw_value(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", " abc ")
        assert _resolve_agent_port(None) == DEFAULT_PROXY_PORT
        assert "Invalid HOLON_PROXY_PORT 'abc', falling back to" in capsys.readouterr().err

    def test_build_agent_env_local_llm_base_trims_and_ignores_whitespace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "   ")
        monkeypatch.delenv("HOLON_AGENT_KEY", raising=False)
        unset_env = build_agent_env("claude", port=8080)
        assert "ANTHROPIC_BASE_URL" not in unset_env

        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "  localhost:8081  ")
        local_env = build_agent_env("claude", port=8080)
        assert local_env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080"

    def test_run_agent_resolves_local_llm_base_via_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        settings = CoherenceSettings(proxy_port=8080, local_llm_base="localhost:8081")
        plan = Recorder(None)
        monkeypatch.setattr(
            "holon_coherence.commands.agents.CoherenceSettings.from_env", staticmethod(lambda *a, **k: settings)
        )
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/claude")
        monkeypatch.setattr("holon_coherence.commands.agents.plan_local_llm_route", plan)
        code = run_agent("claude", [])
        assert code == 1
        assert plan.calls == [(("localhost:8081",), {})]


class TestAgentProxyLocalModel:
    @pytest.mark.parametrize(
        ("agent_name", "options", "expected"),
        [
            ("claude", {"local_llm_base": "localhost:8081", "model": "m"}, ""),
            ("codex", {"local_llm_base": "localhost:8081", "model": "m"}, ""),
        ],
    )
    def test_local_route_declares_profile_model(
        self, agent_name: str, options: dict[str, Any], expected: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ensure = self._stub_runner(monkeypatch)
        assert run_agent(agent_name, [], port=8080, **options) == 0
        assert ensure.calls[0][1]["local_model"] == expected

    def test_no_local_endpoint_passes_no_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ensure = self._stub_runner(monkeypatch)
        assert run_agent("agy", [], port=8080, model="m") == 0
        assert ensure.calls[0][1].get("local_model") is None
        assert ensure.calls[0][1]["host_local_spec"] == ""

    def test_local_endpoint_from_env_counts_as_local(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ensure = self._stub_runner(monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert run_agent("claude", [], port=8080, model="m") == 0
        assert ensure.calls[0][1]["host_local_spec"] != ""

    @staticmethod
    def _stub_runner(monkeypatch: pytest.MonkeyPatch) -> Recorder:
        ensure = Recorder.returning(False)
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.setattr("holon_coherence.commands.agents.resolve_agent_binary", lambda *a, **k: "/bin/agent")
        monkeypatch.setattr("holon_coherence.commands.agents.ensure_proxy_running", ensure)
        monkeypatch.setattr("holon_coherence.commands.agents.probe_host_local_reachable", lambda *a, **k: (True, ""))
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", lambda *a, **k: ())
        monkeypatch.setattr("holon_coherence.commands.agents.build_agent_env", lambda *a, **k: {})
        monkeypatch.setattr("holon_coherence.commands.agents.execute_interactive_process", lambda *a, **k: 0)
        return ensure


_AGENTS_MODULE = "holon_coherence.commands.agents"
_LOCAL_ENDPOINT_ARGV: list[tuple[list[str], dict[str, str]]] = [
    (["agy", "--local-llm-base", "localhost:8081"], {}),
    (["agy", "--local-llm-endpoint", "localhost:8081"], {}),
    (["run-agent", "agy", "--local-llm-base", "localhost:8081"], {}),
    (["run-agent", "agy", "--local-llm-endpoint", "http://localhost:11434/v1"], {}),
    (["agy"], {"HOLON_LOCAL_LLM_BASE": "localhost:8081"}),
    (["run-agent", "agy"], {"HOLON_LOCAL_LLM_BASE": "localhost:8081"}),
]
_GATEWAY_ENV_KEYS = (*EXPECTED_GATEWAY_ENV, "AGY_DISABLE_AUTO_UPDATE")


class _RunnerSpies:
    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, binary: str | None = "/opt/bin/agent", resolve_on_path: bool = False
    ) -> None:
        self.resolve = Recorder.returning(binary)
        self.ensure = Recorder.returning(False)
        self.execute = Recorder.returning(0)
        self.probe = Recorder.returning((True, ""))
        self.stop = Recorder.returning(None)
        self.docker = Recorder.returning(None)
        if not resolve_on_path:
            monkeypatch.setattr(f"{_AGENTS_MODULE}.resolve_agent_binary", self.resolve)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.ensure_proxy_running", self.ensure)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", self.execute)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.probe_host_local_reachable", self.probe)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.stop_proxy_container", self.stop)
        monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr("subprocess.run", self.docker)
        monkeypatch.setattr("subprocess.call", self.docker)

    def all_calls(self) -> list[Any]:
        spies = (self.resolve, self.ensure, self.execute, self.probe, self.stop, self.docker)
        return [call for spy in spies for call in spy.calls]


def _cli_exit_code(argv: list[str]) -> int | str | None:
    with pytest.raises(SystemExit) as exc_info:
        main(argv)
    return exc_info.value.code


class TestAgyGatewayRouteRun:
    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
        for var in (
            "HOLON_LOCAL_LLM_BASE",
            "HOLON_HOST_LOCAL_HOSTS",
            "HOLON_PROXY_PORT",
            "HOLON_AGENT_KEY",
            "NO_PROXY",
            "no_proxy",
            *_GATEWAY_ENV_KEYS,
            *HOSTILE_CALLER_ENV,
        ):
            monkeypatch.delenv(var, raising=False)
        self.reach = Recorder.returning(True)
        monkeypatch.setattr(f"{GATEWAY_MODULE}.endpoint_reachable_from_host", self.reach)

    @staticmethod
    def _fake_agy_on_path(
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        version: str | None = "1.6.4",
        version_answer: str | None = None,
    ) -> str:
        binary = install_fake_agy(tmp_path, version, version_answer=version_answer)
        monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.defpath}")
        assert resolve_agent_binary("agy") == str(binary)
        return str(binary)

    @pytest.mark.parametrize(
        ("agent_args", "options", "reason"),
        [
            (["-p", "x"], {"model": None}, "no local model id is declared"),
            (["--model", "other"], {}, "name the model 'other'"),
            (["-model=other"], {}, "name the model 'other'"),
            (["--settings", "/tmp/s.json"], {}, "the argument '--settings' is not accepted"),
            (["update"], {}, "the argument 'update' is not accepted"),
            (["login"], {}, "the argument 'login' is not accepted"),
            (["-m", "qwen-x"], {}, "the argument '-m' is not accepted"),
            (["--no-server=false"], {}, "the argument '--no-server=false' is not accepted"),
            ([], {"local_llm_base": "http://"}, "is not a usable endpoint"),
            ([], {"local_llm_base": "localhost"}, "names no port"),
            ([], {"local_llm_base": "localhost:8080"}, "cannot be the same as proxy port"),
            ([], {"reachable": False}, "is not reachable"),
        ],
    )
    def test_each_refusal_before_the_version_probe_starts_no_agy_process(
        self,
        agent_args: list[str],
        options: dict[str, Any],
        reason: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            f"{GATEWAY_MODULE}.endpoint_reachable_from_host", Recorder.returning(options.pop("reachable", True))
        )
        self._fake_agy_on_path(tmp_path, monkeypatch)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        run_options: dict[str, Any] = {"port": 8080, "local_llm_base": "localhost:8081", "model": "qwen-x", **options}
        with redirect_stderr(io.StringIO()) as err:
            assert run_agent("agy", agent_args, **run_options) == 1
        assert reason in err.getvalue()
        assert spies.all_calls() == []
        assert agy_calls(tmp_path) == []

    @pytest.mark.parametrize(
        ("version_answer", "reason"),
        [
            ("printf '1.6.3\\n'", "agy 1.6.3 is older than 1.6.4"),
            ("printf 'agy version 1.6.4\\n'", "printed 'agy version 1.6.4' instead of one version"),
            ("echo broken >&2; exit 2", "failed with exit status 2"),
            ("exec sleep 30", "gave no answer within 0.3 seconds"),
        ],
        ids=["old", "unparsable", "failing", "hanging"],
    )
    def test_each_version_refusal_runs_only_the_probe(
        self,
        version_answer: str,
        reason: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        if version_answer.startswith("exec sleep"):
            # why: only the hanging probe may hit the short timeout; a slow runner must not turn the others into one
            monkeypatch.setattr("holon_coherence.commands.agy_version_probe.AGY_VERSION_PROBE_TIMEOUT_SECONDS", 0.3)
        self._fake_agy_on_path(tmp_path, monkeypatch, version_answer=version_answer)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        with redirect_stderr(io.StringIO()) as err:
            assert run_agent("agy", ["-p", "x"], port=8080, local_llm_base="localhost:8081", model="qwen-x") == 1
        assert reason in err.getvalue()
        assert "install or update agy to 1.6.4 or newer outside the local route" in err.getvalue()
        assert spies.all_calls() == []
        assert agy_calls(tmp_path) == ["--version"]

    @pytest.mark.parametrize(("argv", "env"), _LOCAL_ENDPOINT_ARGV)
    def test_cli_without_model_refuses_before_anything_starts(
        self,
        argv: list[str],
        env: dict[str, str],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        self._fake_agy_on_path(tmp_path, monkeypatch)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        assert _cli_exit_code(argv) == 1
        err = capsys.readouterr().err
        assert "no local model id is declared" in err
        assert "Nothing was started and nothing was sent" in err
        assert spies.all_calls() == []

    @pytest.mark.parametrize("seeded_env", [{}, HOSTILE_CALLER_ENV], ids=["clean-env", "hostile-env"])
    @pytest.mark.parametrize("argv_head", [["agy"], ["run-agent", "agy"]])
    def test_set_up_route_starts_agy_with_exact_settings_and_arguments(
        self,
        argv_head: list[str],
        seeded_env: dict[str, str],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        for key, value in seeded_env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("HOLON_AGENT_KEY", "real-secret-key")
        (tmp_path / "ca").mkdir()
        (tmp_path / "ca" / "ca.pem").write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
        binary = self._fake_agy_on_path(tmp_path, monkeypatch)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        reservations: list[int] = []
        reserve = agents_module.reserved_closed_loopback_port

        @contextlib.contextmanager
        def recorded_reservation() -> Generator[int]:
            with reserve() as closed_port:
                reservations.append(closed_port)
                yield closed_port

        monkeypatch.setattr(f"{_AGENTS_MODULE}.reserved_closed_loopback_port", recorded_reservation)
        argv = [*argv_head, "--port", "8080", "--local-llm-base", "localhost:8081", "--model", "qwen-x", "-p", "x"]
        assert _cli_exit_code(argv) == 0
        assert len(spies.ensure.calls) == 1
        ((command, env),) = [call[0] for call in spies.execute.calls]
        assert command == [binary, "--model", "qwen-x", "--no-server", "-p", "x"]
        (closed_port,) = reservations
        assert route_guarded_names(env) == expected_route_env(
            closed_port=closed_port, server_path=LOCALHOST_8081_SERVER_PATH
        )
        assert not any(key in env for key in KEY_VARIABLES)
        assert "real-secret-key" not in env.values()
        assert all(env[var].startswith(str(tmp_path)) for var in CA_ENV_VARS)
        assert self.reach.calls == [((LocalTarget("localhost", 8081),), {})]
        assert agy_calls(tmp_path) == ["--version"]

    @pytest.mark.parametrize(("ephemeral", "stops"), [(True, 1), (False, 0)])
    def test_unreachable_from_container_after_start_refuses_and_tears_down(
        self,
        ephemeral: bool,
        stops: int,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self._fake_agy_on_path(tmp_path, monkeypatch)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        spies.ensure = Recorder.returning(True)
        spies.probe = Recorder.returning((False, "connection refused"))
        monkeypatch.setattr(f"{_AGENTS_MODULE}.ensure_proxy_running", spies.ensure)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.probe_host_local_reachable", spies.probe)
        options: dict[str, Any] = {"port": 8080, "local_llm_base": "localhost:8081", "model": "qwen-x"}
        assert run_agent("agy", ["-p", "x"], ephemeral=ephemeral, **options) == 1
        assert "cannot reach the local endpoint localhost:8081" in capsys.readouterr().err
        assert spies.execute.calls == []
        assert len(spies.stop.calls) == stops

    def test_agy_without_local_endpoint_runs_as_before(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "https://cloud.example")
        monkeypatch.setenv("HOLON_AGENT_KEY", "real-secret-key")
        binary = self._fake_agy_on_path(tmp_path, monkeypatch, version=None)
        spies = _RunnerSpies(monkeypatch, resolve_on_path=True)
        assert run_agent("agy", ["-p", "x"], port=8080, model="qwen-x") == 0
        assert spies.ensure.calls == [((), {"port": 8080, "host_local_spec": ""})]
        ((command, env),) = [call[0] for call in spies.execute.calls]
        assert command == [binary, "-p", "x"]
        assert env["AGY_LLM_GATEWAY_URL"] == "https://cloud.example"
        assert not any(key in env for key in _GATEWAY_ENV_KEYS if key != "AGY_LLM_GATEWAY_URL")
        assert env["GEMINI_API_KEY"] == "real-secret-key"
        assert self.reach.calls == []
        assert agy_calls(tmp_path) == []

    def test_missing_binary_is_reported_before_anything_starts(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        spies = _RunnerSpies(monkeypatch, binary=None)
        assert run_agent("agy", [], port=8080, local_llm_base="localhost:8081", model="qwen-x") == 1
        assert "not found on PATH" in capsys.readouterr().err
        assert spies.ensure.calls == []
        assert spies.execute.calls == []

    def test_empty_local_endpoint_does_not_refuse(self, monkeypatch: pytest.MonkeyPatch) -> None:
        spies = _RunnerSpies(monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "")
        assert run_agent("agy", ["-p", "x"], port=8080) == 0
        assert spies.execute.calls[0][0][0] == ["/opt/bin/agent", "-p", "x"]

    @pytest.mark.parametrize("agent_name", ["claude", "codex", "opencode", "pi"])
    def test_other_harnesses_with_local_endpoint_run_as_before(
        self, agent_name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        spies = _RunnerSpies(monkeypatch)
        assert _cli_exit_code([agent_name, "--port", "8080", "--local-llm-base", "localhost:8081", "-p", "x"]) == 0
        assert len(spies.ensure.calls) == 1
        assert spies.ensure.calls[0][1]["host_local_spec"] != ""
        ((command, env),) = [call[0] for call in spies.execute.calls]
        assert command == ["/opt/bin/agent", "-p", "x"]
        assert not any(key in env for key in _GATEWAY_ENV_KEYS)
        assert self.reach.calls == []

    @pytest.mark.parametrize("argv", [["agy", "--help"], ["run-agent", "--help"]])
    def test_help_states_agy_gateway_route(self, argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
        assert _cli_exit_code(argv) == 0
        out = " ".join(capsys.readouterr().out.split())
        assert "agy starts only through its model gateway setting pointed at the proxy" in out
        assert "--model and a reachable endpoint with a port" in out
        assert "(-p, --print, --prompt, -i or --prompt-interactive with its text) starts" in out
        assert "--model <id> and --no-server are the only other accepted arguments" in out
        assert "'agy --version' with no network route and must be 1.6.4 or newer" in out
        assert "'holon-coherence run' always refuses it" in out
        assert "HOLON_LOCAL_LLM_BASE" in out

    @pytest.mark.parametrize(
        ("argv", "message"),
        [
            (["agy"], "no local model id is declared"),
            (["run-agent", "agy"], "no local model id is declared"),
            (["run", "agy"], "cannot pass the launch arguments that keep 'agy'"),
            (["run", "--", "agy"], "cannot pass the launch arguments that keep 'agy'"),
        ],
    )
    def test_agy_refused_after_local_proxy_start(
        self,
        argv: list[str],
        message: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )
        host = _fake_host(monkeypatch)
        ensure_proxy_running(port=8080, host_local_spec=_local_route_spec())
        assert len(_docker_run_cmds(host)) == 1
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        self._fake_agy_on_path(tmp_path, monkeypatch)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.resolve_agent_binary", resolve_agent_binary)
        execute = Recorder.returning(0)
        popen = Recorder.returning(None)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", execute)
        monkeypatch.setattr("subprocess.Popen", popen)
        assert _cli_exit_code(argv) not in (0, None)
        assert message in capsys.readouterr().err
        assert len(_docker_run_cmds(host)) == 1
        assert execute.calls == []
        assert popen.calls == []

    def test_agy_without_endpoint_on_proxy_holding_local_target_runs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", _local_route_spec())
        spies = _RunnerSpies(monkeypatch)
        assert run_agent("agy", ["-p", "x"], port=8080) == 0
        assert spies.ensure.calls == [((), {"port": 8080, "host_local_spec": ""})]
        assert spies.execute.calls[0][0][0] == ["/opt/bin/agent", "-p", "x"]
        assert len(spies.execute.calls) == 1


_BYPASS_FRAGMENT = "bypass the holon-coherence proxy"


class TestAgyGatewayBypassWarning:
    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
        for var in ("HOLON_LOCAL_LLM_BASE", "HOLON_PROXY_PORT", "HOLON_AGENT_KEY", "AGY_LLM_GATEWAY_URL"):
            monkeypatch.delenv(var, raising=False)

    def test_loopback_gateway_warns_once_and_reaches_agy_unchanged(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://localhost:11434")
        spies = _RunnerSpies(monkeypatch)
        spies.execute = Recorder.returning(6)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", spies.execute)
        assert run_agent("agy", ["-p", "hi"], port=8080) == 6
        err = capsys.readouterr().err
        assert err.count(_BYPASS_FRAGMENT) == 1
        assert "http://localhost:11434" in err
        ((command, env),) = [call[0] for call in spies.execute.calls]
        assert command == ["/opt/bin/agent", "-p", "hi"]
        assert env["AGY_LLM_GATEWAY_URL"] == "http://localhost:11434"
        for no_proxy_var in ("NO_PROXY", "no_proxy"):
            assert {"127.0.0.1", "localhost"} <= set(env[no_proxy_var].split(","))

    def test_loopback_gateway_warning_never_prints_gateway_secrets(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        gateway_url = "http://u:secret@localhost:11434/?token=tok3n#frag"
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", gateway_url)
        spies = _RunnerSpies(monkeypatch)
        spies.execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", spies.execute)
        assert run_agent("agy", ["-p", "hi"], port=8080) == 0
        err = capsys.readouterr().err
        assert err.count(_BYPASS_FRAGMENT) == 1
        for fragment in ("secret", "tok3n", "frag"):
            assert fragment not in err
        ((_command, env),) = [call[0] for call in spies.execute.calls]
        assert env["AGY_LLM_GATEWAY_URL"] == gateway_url

    @pytest.mark.parametrize(
        ("agent_name", "gateway_url"),
        [
            ("agy", "http://127.0.0.1:8080"),
            ("agy", "http://192.168.2.13:11434"),
            ("agy", None),
            ("claude", "http://localhost:11434"),
        ],
    )
    def test_proxy_port_non_loopback_unset_or_other_agent_does_not_warn(
        self,
        agent_name: str,
        gateway_url: str | None,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        if gateway_url is not None:
            monkeypatch.setenv("AGY_LLM_GATEWAY_URL", gateway_url)
        spies = _RunnerSpies(monkeypatch)
        assert run_agent(agent_name, ["-p", "hi"], port=8080) == 0
        assert _BYPASS_FRAGMENT not in capsys.readouterr().err
        assert len(spies.execute.calls) == 1

    def test_declared_endpoint_does_not_warn(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://localhost:11434")
        spies = _RunnerSpies(monkeypatch)

        @contextlib.contextmanager
        def fixed_closed_port() -> Generator[int]:
            yield 65000

        monkeypatch.setattr(f"{_AGENTS_MODULE}.reserved_closed_loopback_port", fixed_closed_port)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.plan_agy_gateway_route", Recorder.returning("route refused"))
        options: dict[str, Any] = {"port": 8080, "local_llm_base": "localhost:8081", "model": "m"}
        assert run_agent("agy", ["-p", "hi"], **options) == 1
        err = capsys.readouterr().err
        assert "route refused" in err
        assert _BYPASS_FRAGMENT not in err
        assert spies.execute.calls == []


class TestLocalServerNamesHandshake:
    HANDSHAKE = "holon_coherence.commands.local_server_handshake.fetch_capability"

    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))

    @pytest.mark.parametrize("agent", ["claude", "codex"])
    def test_older_proxy_is_refused_before_the_agent_starts(self, monkeypatch: pytest.MonkeyPatch, agent: str) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        monkeypatch.setattr(self.HANDSHAKE, lambda _port: None)
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.is_port_in_use", Recorder.returning(True))
        with pytest.raises(CommandExit) as exc_info:
            run_agent(agent, ["-p", "x"], port=8080, local_llm_base="localhost:8081")
        assert "holon-coherence start --build" in (exc_info.value.message or "")
        assert execute.calls == []

    def test_newer_proxy_lets_the_agent_start_with_its_named_server(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        probe = Recorder.returning(capability_document())
        monkeypatch.setattr(self.HANDSHAKE, probe)
        assert run_agent("claude", ["-p", "x"], port=8080, local_llm_base="localhost:8081") == 0
        assert probe.calls == [((8080,), {})]
        (_, env), _ = execute.calls[0]
        assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080/holon-local/localhost:8081"

    def test_without_a_local_endpoint_the_proxy_is_not_asked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_host(monkeypatch)
        execute = Recorder.returning(0)
        monkeypatch.setattr(f"{_AGENTS_MODULE}.execute_interactive_process", execute)
        probe = Recorder.returning(None)
        monkeypatch.setattr(self.HANDSHAKE, probe)
        assert run_agent("claude", ["-p", "x"], port=8080) == 0
        assert probe.calls == []
        assert len(execute.calls) == 1
