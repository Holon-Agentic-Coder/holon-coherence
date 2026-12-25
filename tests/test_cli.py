from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from collections.abc import Callable, Generator, Iterator

import pytest

from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agent_flags import extract_runner_flags
from holon_coherence.commands.agents import run_agent
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.host_local import HOST_LOCAL_ENV_VAR, decode_targets
from holon_coherence.settings import DEFAULT_PROXY_PORT
from tests.commands.test_workload_command import ENDPOINT_SECRETS, SECRET_ENDPOINT, UNUSABLE_ENDPOINTS
from tests.recorder import Recorder

_AGENTS = "holon_coherence.commands.agents"
_START = "holon_coherence.commands.start"
_LIFECYCLE = "holon_coherence.container.lifecycle"


@pytest.fixture(autouse=True)
def _isolate_web_token_and_headless_default(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorder]:
    snapshot = dict(os.environ)
    save = Recorder.returning(None)
    monkeypatch.delenv("HOLON_COHERENCE_WEB", raising=False)
    monkeypatch.setattr(f"{_START}.save_web_token", save)
    try:
        yield save
    finally:
        # why: main() writes os.environ directly and monkeypatch only undoes its own edits
        os.environ.clear()
        os.environ.update(snapshot)


def _completed(cmd: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=cmd or [], returncode=0, stdout="", stderr="")


def _stub_docker_start(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    run = Recorder.returning(_completed())
    monkeypatch.setattr(f"{_START}.is_in_container", Recorder.returning(False))
    monkeypatch.setattr(f"{_LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{_LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
    monkeypatch.setattr(os, "makedirs", Recorder.returning(None))
    monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
    monkeypatch.setattr(subprocess, "run", run)
    return run


def _stub_port_in_use(monkeypatch: pytest.MonkeyPatch, fake_in_use: Callable[..., bool]) -> None:
    monkeypatch.setattr(f"{_START}.is_port_in_use", fake_in_use)
    monkeypatch.setattr(f"{_LIFECYCLE}.is_port_in_use", fake_in_use)


def _stub_codex_runner(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    ensure = Recorder.returning(False)
    monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning("/bin/dummy-agent"))
    monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", ensure)
    monkeypatch.setattr(f"{_AGENTS}.execute_interactive_process", Recorder.returning(0))
    return ensure


def _capture_in_container_run(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    launched: list[list[str]] = []

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        launched.append(list(cmd))
        return _completed(cmd)

    monkeypatch.setattr(f"{_START}.is_in_container", lambda: True)
    monkeypatch.setattr(subprocess, "run", fake_run)
    return launched


class TestCLIDispatchAndMain:
    def test_direct_alias_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["agy", "--ephemeral", "--port", "9090", "-p", "fix issue"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [
            (("agy", ["-p", "fix issue"]), {"ephemeral": True, "port": 9090, "local_llm_base": None})
        ]

    def test_run_agent_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "claude", "--port", "8085", "src/main.py"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [
            (("claude", ["src/main.py"]), {"ephemeral": False, "port": 8085, "local_llm_base": None})
        ]

    def test_run_agent_unsupported_agent(self) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "unknown-agent"])
        assert exc.value.code == 1

    def test_stop_subcommand_dispatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = Recorder.returning(True)
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        main(["stop"])
        assert stop.calls == [(("holon-coherence-proxy",), {})]

        stop = Recorder.returning(True)
        monkeypatch.setattr(ProxyLifecycle, "stop", stop)
        main(["stop", "--name", "sandbox-custom"])
        assert stop.calls == [(("sandbox-custom",), {})]

    def test_status_and_logs_subcommand_dispatch_with_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        status = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_status", status)
        main(["status", "--name", "sandbox-custom"])
        assert len(status.calls) == 1
        assert status.calls[-1][0][0].name == "sandbox-custom"

        logs = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.docker_ops.handle_logs", logs)
        main(["logs", "--name", "sandbox-custom", "-f"])
        assert len(logs.calls) == 1
        assert logs.calls[-1][0][0].name == "sandbox-custom"
        assert logs.calls[-1][0][0].follow is True

    def test_port_configuration_from_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9999")
        ensure = _stub_codex_runner(monkeypatch)
        run_agent("codex", [])
        assert ensure.calls == [((), {"port": 9999, "host_local_spec": ""})]

    def test_port_flag_overrides_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9999")
        ensure = _stub_codex_runner(monkeypatch)
        run_agent("codex", [], port=7777)
        assert ensure.calls == [((), {"port": 7777, "host_local_spec": ""})]

    @pytest.mark.parametrize("invalid_port", ["0", "70000", "abc"])
    def test_run_agent_invalid_env_port_fallback(
        self, invalid_port: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", invalid_port)
        ensure = _stub_codex_runner(monkeypatch)
        run_agent("codex", [])
        assert ensure.calls == [((), {"port": DEFAULT_PROXY_PORT, "host_local_spec": ""})]
        captured = capsys.readouterr()
        expected_warning = f"⚠️  Invalid HOLON_PROXY_PORT '{invalid_port}', falling back to {DEFAULT_PROXY_PORT}."
        assert expected_warning in captured.err

    def test_run_agent_flexible_argument_ordering(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "--ephemeral", "claude", "-p", "fix issue"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [
            (("claude", ["-p", "fix issue"]), {"ephemeral": True, "port": None, "local_llm_base": None})
        ]

    def test_run_agent_flexible_ordering_with_port(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "--port", "9090", "--ephemeral", "claude"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [(("claude", []), {"ephemeral": True, "port": 9090, "local_llm_base": None})]

    def test_direct_alias_help_passthrough_after_delimiter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["claude", "--", "--help"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [
            (("claude", ["--help"]), {"ephemeral": False, "port": None, "local_llm_base": None})
        ]

    def test_run_agent_help_passthrough_after_delimiter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "--ephemeral", "claude", "--", "--help"])
        assert exc.value.code == 0
        assert run_agent_stub.calls == [
            (("claude", ["--help"]), {"ephemeral": True, "port": None, "local_llm_base": None})
        ]

    def test_direct_alias_runner_help_intercept(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["claude", "--help"])
        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert "usage: holon-coherence claude" in captured.out
        assert "[--local-llm-base BASE]" in captured.out

    def test_run_agent_runner_help_intercept(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "claude", "--help"])
        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert "usage: holon-coherence claude" in captured.out
        assert "[--local-llm-base BASE]" in captured.out

    def test_run_agent_general_help(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["run-agent", "--help"])
        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert "usage: holon-coherence run-agent" in captured.out
        assert "[--local-llm-base BASE]" in captured.out

    def test_run_agent_parameterless_exits_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["run-agent"])
        assert exc.value.code == 1
        captured = capsys.readouterr()
        assert "usage: holon-coherence run-agent" in captured.out
        assert "[--local-llm-base BASE]" in captured.out

    def test_parameterless_cli_prints_usage_to_stderr_and_exits_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main([])
        assert exc.value.code == 1
        captured = capsys.readouterr()
        assert "usage: holon-coherence" in captured.err

    def test_runner_help_mentions_delimiter_note(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["claude", "--help"])
        assert exc.value.code == 0
        captured = capsys.readouterr()
        assert "note:" in captured.out
        assert "Use '--' to pass flags directly to the underlying agent" in captured.out

    def test_run_command_deduplicates_no_proxy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,api.github.com,internal.corp.com,127.0.0.1")
        captured_env: dict[str, str] = {}

        def fake_execute(cmd: list[str], env: dict[str, str]) -> int:
            captured_env.update(env)
            return 0

        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", fake_execute)
        with pytest.raises(SystemExit) as exc:
            main(["run", "--", "echo", "hello"])
        assert exc.value.code == 0
        entries = captured_env["NO_PROXY"].split(",")
        assert len(entries) == len(set(entries))
        assert "internal.corp.com" in entries
        assert "127.0.0.1" in entries
        assert captured_env["no_proxy"] == captured_env["NO_PROXY"]

    def test_run_command_sets_merged_ca_in_node_extra_ca_certs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured_env: dict[str, str] = {}

        def fake_execute(cmd: list[str], env: dict[str, str]) -> int:
            captured_env.update(env)
            return 0

        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(
            "holon_coherence.commands.runner.get_or_create_merged_ca_bundle", Recorder.returning("/mock/merged.crt")
        )
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", fake_execute)
        with pytest.raises(SystemExit) as exc:
            main(["run", "--", "echo", "hello"])
        assert exc.value.code == 0
        assert captured_env["NODE_EXTRA_CA_CERTS"] == "/mock/merged.crt"
        assert captured_env["SSL_CERT_FILE"] == "/mock/merged.crt"
        assert captured_env["GIT_SSL_CAINFO"] == "/mock/merged.crt"

    def test_run_command_uses_execute_interactive_process(self, monkeypatch: pytest.MonkeyPatch) -> None:
        execute = Recorder.returning(42)
        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", execute)
        with pytest.raises(SystemExit) as exc:
            main(["run", "--", "my-tool", "--flag"])
        assert exc.value.code == 42
        assert len(execute.calls) == 1
        cmd_arg = execute.calls[-1][0][0]
        assert cmd_arg == ["my-tool", "--flag"]

    def test_start_command_defaults_port_to_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9191")
        run = _stub_docker_start(monkeypatch)
        main(["start", "-d"])
        assert len(run.calls) == 2
        docker_cmd = run.calls[1][0][0]
        assert "--init" in docker_cmd
        port_index = docker_cmd.index("-p") + 1
        assert docker_cmd[port_index] == "127.0.0.1:9191:8080"

    def test_start_command_default_port_fallback_on_invalid_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "invalid_port")
        run = _stub_docker_start(monkeypatch)
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        main(["start", "-d"])
        docker_cmd = run.calls[1][0][0]
        assert "--init" in docker_cmd
        port_index = docker_cmd.index("-p") + 1
        assert docker_cmd[port_index] == f"127.0.0.1:{DEFAULT_PROXY_PORT}:8080"

    def test_start_command_interactive_includes_init_flag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = _stub_docker_start(monkeypatch)
        main(["start"])
        assert len(run.calls) == 2
        docker_cmd = run.calls[1][0][0]
        assert "--init" in docker_cmd
        assert "--rm" in docker_cmd

    def test_start_command_rejects_removed_native_flag(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["start", "--native"])
        assert exc_info.value.code == 2
        assert "--native" in capsys.readouterr().err

    def test_in_container_start_still_launches_mitmproxy_directly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        launched = _capture_in_container_run(monkeypatch)
        main(["start", "--port", "8080"])

        assert len(launched) == 1, "no Docker command may run inside the container"
        cmd = launched[0]
        assert cmd[0].endswith("mitmdump")
        assert "-s" in cmd
        assert cmd[-2:] == ["--listen-port", "8080"]
        assert "mitm_addon.py" in cmd[cmd.index("-s") + 1]

    def test_start_command_with_web_flag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = _stub_docker_start(monkeypatch)
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(f"{_START}.save_web_token", Recorder.returning(None))
        main(["start", "-d", "--web"])
        assert len(run.calls) == 2
        docker_cmd = run.calls[1][0][0]
        assert "-p" in docker_cmd
        expected_web_port_mapping = "127.0.0.1:8081:8081"
        assert expected_web_port_mapping in docker_cmd
        assert "--web" in docker_cmd
        web_port_idx = docker_cmd.index("--web-port") + 1
        assert docker_cmd[web_port_idx] == "8081"

    def test_start_command_proxy_port_conflict_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_in_use(port: int, host: str = "127.0.0.1") -> bool:
            return port == 8080

        run = _stub_docker_start(monkeypatch)
        _stub_port_in_use(monkeypatch, fake_in_use)
        main(["start", "-d"])
        docker_cmd = next(call[0][0] for call in run.calls if call[0][0][:2] == ["docker", "run"])
        port_index = docker_cmd.index("-p") + 1
        assert docker_cmd[port_index] == "127.0.0.1:8081:8080"
        assert "HOLON_PROXY_PORT=8081" in docker_cmd

    def test_start_command_web_port_conflict_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_in_use(port: int, host: str = "127.0.0.1") -> bool:
            return port == 8081

        run = _stub_docker_start(monkeypatch)
        _stub_port_in_use(monkeypatch, fake_in_use)
        monkeypatch.setattr(f"{_START}.save_web_token", Recorder.returning(None))
        main(["start", "-d", "--web"])
        docker_cmd = run.calls[1][0][0]
        assert "127.0.0.1:8082:8081" in docker_cmd

    def test_start_command_proxy_and_web_port_conflict_prevents_collision(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_in_use(port: int, host: str = "127.0.0.1") -> bool:
            return port in (8080, 8081)

        run = _stub_docker_start(monkeypatch)
        _stub_port_in_use(monkeypatch, fake_in_use)
        monkeypatch.setattr(f"{_START}.save_web_token", Recorder.returning(None))
        main(["start", "-d", "--web"])
        docker_cmd = next(call[0][0] for call in run.calls if call[0][0][:2] == ["docker", "run"])
        expected_proxy_fallback_mapping = "127.0.0.1:8082:8080"
        expected_web_fallback_mapping = "127.0.0.1:8083:8081"
        assert expected_proxy_fallback_mapping in docker_cmd
        assert expected_web_fallback_mapping in docker_cmd

    def test_start_command_with_custom_web_port(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = _stub_docker_start(monkeypatch)
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        monkeypatch.setattr(f"{_START}.save_web_token", Recorder.returning(None))
        main(["start", "-d", "--web", "--web-port", "9090"])
        assert len(run.calls) == 2
        docker_cmd = run.calls[1][0][0]
        assert "127.0.0.1:9090:8081" in docker_cmd
        assert "--web" in docker_cmd
        web_port_idx = docker_cmd.index("--web-port") + 1
        assert docker_cmd[web_port_idx] == "8081"

    def test_start_command_with_no_web_flag_omits_web_port(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = _stub_docker_start(monkeypatch)
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        main(["start", "-d", "--no-web"])
        assert len(run.calls) == 2
        docker_cmd = run.calls[1][0][0]
        assert "--web" not in docker_cmd
        assert "--web-port" not in docker_cmd
        assert not any("8081" in arg for arg in docker_cmd)

    def test_in_container_start_with_web_passes_web_host(self, monkeypatch: pytest.MonkeyPatch) -> None:
        launched = _capture_in_container_run(monkeypatch)
        monkeypatch.setattr(f"{_START}.save_web_token", Recorder.returning(None))
        main(["start", "--web", "--web-port", "8081"])

        assert len(launched) == 1
        cmd = launched[0]
        assert cmd[0].endswith("mitmweb")
        assert "--web-host" in cmd
        host_idx = cmd.index("--web-host") + 1
        assert cmd[host_idx] == "0.0.0.0"
        assert "--web-port" in cmd
        port_idx = cmd.index("--web-port") + 1
        assert cmd[port_idx] == "8081"


class TestEndToEndDispatch:
    def test_main_agent_missing_binary_exits_one(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(shutil, "which", Recorder.returning(None))
        with pytest.raises(SystemExit) as exc_info:
            main(["agy"])
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "not found on PATH" in captured.err

    def test_main_run_agent_missing_binary_exits_one(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(shutil, "which", Recorder.returning(None))
        with pytest.raises(SystemExit) as exc_info:
            main(["run-agent", "claude"])
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "not found on PATH" in captured.err

    def test_main_maps_command_exit_to_stderr_and_code(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.runner.handle_run", Recorder(CommandExit(7, "boom")))
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "echo"])
        assert exc_info.value.code == 7
        assert capsys.readouterr().err == "boom\n"

    def test_main_maps_messageless_command_exit_to_code_only(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.runner.handle_run", Recorder(CommandExit(3)))
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "echo"])
        assert exc_info.value.code == 3
        assert capsys.readouterr().err == ""

    def test_main_run_without_command_exits_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["run"])
        assert exc_info.value.code == 1
        assert capsys.readouterr().err == "Error: No command specified to run.\n"

    def test_main_agent_flag_usage_error_exits_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["pi", "--port"])
        assert exc_info.value.code == 1
        assert capsys.readouterr().err == "Error: Option --port requires an argument.\n"


class TestLocalLlmRunnerFlag:
    HOST_IPS = ("192.168.2.13",)

    def _stub_pi_runner(self, monkeypatch: pytest.MonkeyPatch, probe: Recorder) -> tuple[Recorder, Recorder]:
        ensure = Recorder.returning(False)
        agent_env = Recorder.returning({})
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning("/bin/pi"))
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(self.HOST_IPS))
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", ensure)
        monkeypatch.setattr(f"{_AGENTS}.probe_host_local_reachable", probe)
        monkeypatch.setattr(f"{_AGENTS}.build_agent_env", agent_env)
        monkeypatch.setattr(f"{_AGENTS}.execute_interactive_process", Recorder.returning(0))
        return ensure, agent_env

    def test_flag_extraction_equals_form(self) -> None:
        flags = extract_runner_flags(["--local-llm-base=localhost:8081", "-p", "fix issue"])
        assert flags.local_llm_base == "localhost:8081"
        assert flags.agent_args == ["-p", "fix issue"]

    def test_flag_extraction_separated_form_before_delimiter(self) -> None:
        flags = extract_runner_flags(["--local-llm-base", "127.0.0.1:8081", "--", "--model", "qwen"])
        assert flags.local_llm_base == "127.0.0.1:8081"
        assert flags.agent_args == ["--model", "qwen"]

    def test_flag_is_not_forwarded_to_the_agent(self) -> None:
        flags = extract_runner_flags(["--local-llm-base", "localhost:8081"])
        assert flags.agent_args == []

    def test_base_url_value_is_accepted(self) -> None:
        flags = extract_runner_flags(["--local-llm-base=http://localhost:11434/v1"])
        assert flags.local_llm_base == "http://localhost:11434/v1"

    def test_missing_argument_exits(self) -> None:
        with pytest.raises(CommandExit) as exc_info:
            extract_runner_flags(["--local-llm-base"])
        assert exc_info.value.exit_code == 1
        assert "--local-llm-base requires an argument" in (exc_info.value.message or "")

    def test_missing_argument_before_delimiter_exits(self) -> None:
        with pytest.raises(CommandExit) as exc_info:
            extract_runner_flags(["--local-llm-base", "--", "-p", "hi"])
        assert exc_info.value.exit_code == 1
        assert "--local-llm-base requires an argument" in (exc_info.value.message or "")

    def test_empty_equals_argument_exits(self) -> None:
        with pytest.raises(CommandExit) as exc_info:
            extract_runner_flags(["--local-llm-base="])
        assert exc_info.value.exit_code == 1
        assert "--local-llm-base requires an argument" in (exc_info.value.message or "")

    def test_main_dispatch_passes_flag_through(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run_agent_stub = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", run_agent_stub)
        with pytest.raises(SystemExit):
            main(["pi", "--local-llm-base", "localhost:8081", "-p", "hi"])
        assert run_agent_stub.calls[-1][1]["local_llm_base"] == "localhost:8081"

    def test_invalid_endpoint_fails_before_proxy_starts(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ensure = Recorder.returning(False)
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning("/bin/pi"))
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", ensure)
        code = run_agent("pi", [], local_llm_base="localhost:notaport")
        assert code == 1
        assert ensure.calls == []
        assert "--local-llm-base" in capsys.readouterr().err

    def test_route_is_passed_to_container_and_pruned_from_no_proxy(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        ensure, agent_env = self._stub_pi_runner(monkeypatch, Recorder.returning((True, "")))
        assert run_agent("pi", [], local_llm_base="localhost:8081") == 0

        spec = decode_targets(ensure.calls[-1][1]["host_local_spec"])
        assert {target.host for target in spec} == {"localhost", "127.0.0.1", "::1", *self.HOST_IPS}
        assert {target.port for target in spec} == {8081}

        dropped = set(agent_env.calls[-1][1]["drop_no_proxy"])
        assert {"localhost", "127.0.0.1", "::1"} <= dropped
        assert "github.com" not in dropped
        assert "169.254.169.254" not in dropped
        assert "intercepted" in capsys.readouterr().out

    def test_unreachable_host_keeps_the_bypass(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        _, agent_env = self._stub_pi_runner(monkeypatch, Recorder.returning((False, "Connection refused")))
        assert run_agent("pi", [], local_llm_base="localhost:8081") == 0

        assert agent_env.calls[-1][1]["drop_no_proxy"] == ()
        captured = capsys.readouterr()
        assert "Keeping NO_PROXY as-is" in captured.err
        assert "NOT intercepted" in captured.err

    def test_host_ip_declaration_leaves_loopback_bypass_alone(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        _, agent_env = self._stub_pi_runner(monkeypatch, Recorder.returning((True, "")))
        run_agent("pi", [], local_llm_base="192.168.2.13:8081")

        assert agent_env.calls[-1][1]["drop_no_proxy"] == ()
        assert "already intercepted" in capsys.readouterr().out

    def test_wildcard_no_proxy_is_refused_not_rewritten(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("NO_PROXY", "*")
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        _, agent_env = self._stub_pi_runner(monkeypatch, Recorder.returning((True, "")))
        run_agent("pi", [], local_llm_base="localhost:8081")

        assert agent_env.calls[-1][1]["drop_no_proxy"] == ()
        assert "refusing to rewrite" in capsys.readouterr().err

    def test_unreachable_lan_ip_reports_warning_not_success(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        _, agent_env = self._stub_pi_runner(monkeypatch, Recorder.returning((False, "exit code 3")))
        run_agent("pi", [], local_llm_base="192.168.2.13:8081")

        assert agent_env.calls[-1][1]["drop_no_proxy"] == ()
        captured = capsys.readouterr()
        assert "Container cannot reach 192.168.2.13:8081" in captured.err
        assert "traffic will still be sent to the proxy" in captured.err
        assert "already intercepted" not in captured.out

    def test_local_llm_base_port_collision_with_proxy_port_fails(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "8080")
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning("/bin/pi"))
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(self.HOST_IPS))
        exit_code = run_agent("pi", [], local_llm_base="localhost:8080", port=8080)
        assert exit_code == 1
        captured = capsys.readouterr()
        assert "cannot be the same as proxy port" in captured.err

    def test_portless_local_llm_base_skips_reachability_probe(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        probe = Recorder()
        _, agent_env = self._stub_pi_runner(monkeypatch, probe)
        run_agent("pi", [], local_llm_base="localhost")

        assert probe.calls == []
        captured = capsys.readouterr()
        assert "without a port skips the container reachability preflight" in captured.err
        assert "localhost" in agent_env.calls[-1][1]["drop_no_proxy"]

    def test_local_llm_base_fallback_from_env_var(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        ensure, _ = self._stub_pi_runner(monkeypatch, Recorder.returning((True, "")))
        run_agent("pi", [])

        assert "localhost:8081" in ensure.calls[-1][1]["host_local_spec"]

    def test_start_command_supports_local_llm_base_flag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        run = _stub_docker_start(monkeypatch)
        monkeypatch.setattr(f"{_START}.is_port_in_use", Recorder.returning(False))
        main(["start", "--local-llm-base", "localhost:11434", "-d"])

        cmd = run.calls[-1][0][0]
        assert any("HOLON_HOST_LOCAL_HOSTS=" in arg and "localhost:11434" in arg for arg in cmd)
        assert any("HOLON_PROXY_PORT=8080" in arg for arg in cmd)

    def test_start_command_rejects_matching_proxy_and_local_llm_port(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["start", "--port", "8080", "--local-llm-base", "localhost:8080"])
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Error: --local-llm-base port (8080) cannot be the same as proxy port (8080)." in captured.err

    def test_start_command_does_not_mutate_host_os_environ(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        _stub_docker_start(monkeypatch)
        main(["start", "--local-llm-base", "localhost:11434", "-d"])
        assert HOST_LOCAL_ENV_VAR not in os.environ


_SEPARATOR_PREFIXES = (["--"], ["--", "--"])


class TestLeadingSeparatorDispatch:
    @pytest.fixture(autouse=True)
    def _hermetic_launch(self, monkeypatch: pytest.MonkeyPatch) -> Recorder:
        execute = Recorder()
        for name in ("HOLON_LOCAL_LLM_BASE", "HOLON_PROXY_PORT", "AGY_LLM_GATEWAY_URL"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(f"{_AGENTS}.resolve_agent_binary", Recorder.returning("/bin/agent"))
        monkeypatch.setattr(f"{_AGENTS}.ensure_proxy_running", Recorder.returning(False))
        monkeypatch.setattr(f"{_AGENTS}.probe_host_local_reachable", Recorder.returning((True, "")))
        monkeypatch.setattr(f"{_AGENTS}.stop_proxy_container", Recorder.returning(None))
        monkeypatch.setattr(f"{_AGENTS}.execute_interactive_process", execute)
        monkeypatch.setattr(f"{_START}.detect_host_addresses", Recorder.returning(()))
        return execute

    @staticmethod
    def _outcome(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[object, str]:
        with pytest.raises(SystemExit) as exc_info:
            main(argv)
        return exc_info.value.code, capsys.readouterr().err

    @staticmethod
    def _stub_execute(monkeypatch: pytest.MonkeyPatch, exit_code: int) -> Recorder:
        execute = Recorder.returning(exit_code)
        monkeypatch.setattr(f"{_AGENTS}.execute_interactive_process", execute)
        return execute

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_refuses_agy_flag_endpoint_like_direct_form(
        self, prefix: list[str], capsys: pytest.CaptureFixture[str]
    ) -> None:
        direct = ["run-agent", "agy", "--local-llm-base", "localhost:8081", "-p", "hi"]
        code, err = self._outcome(direct, capsys)
        assert code == 1
        assert "no local model id is declared" in err
        assert self._outcome([*prefix, *direct], capsys) == (code, err)

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_refuses_agy_env_endpoint_like_direct_form(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        code, err = self._outcome(["agy", "-p", "hi"], capsys)
        assert code == 1
        assert "no local model id is declared" in err
        assert self._outcome([*prefix, "agy", "-p", "hi"], capsys) == (code, err)

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_with_blank_env_endpoint_returns_agy_exit_code(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "")
        execute = self._stub_execute(monkeypatch, 7)
        assert self._outcome(["agy", "-p", "hi"], capsys)[0] == 7
        assert self._outcome([*prefix, "agy", "-p", "hi"], capsys)[0] == 7
        assert [call[0][0] for call in execute.calls] == [["/bin/agent", "-p", "hi"]] * 2

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_rejects_empty_endpoint_flag_like_direct_form(
        self, prefix: list[str], capsys: pytest.CaptureFixture[str]
    ) -> None:
        direct = ["agy", "--local-llm-base=", "-p", "hi"]
        code, err = self._outcome(direct, capsys)
        assert code == 1
        assert self._outcome([*prefix, *direct], capsys) == (code, err)

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_keeps_runner_flags_out_of_agy_arguments(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        plan = Recorder.returning("gateway route refused")

        @contextlib.contextmanager
        def fixed_closed_port() -> Generator[int]:
            yield 65000

        monkeypatch.setattr(f"{_AGENTS}.plan_agy_gateway_route", plan)
        monkeypatch.setattr(f"{_AGENTS}.reserved_closed_loopback_port", fixed_closed_port)
        direct = ["run-agent", "agy", "--local-llm-base", "localhost:8081", "--model", "m", "-p", "hi"]
        assert self._outcome(direct, capsys) == (1, "gateway route refused\n")
        assert self._outcome([*prefix, *direct], capsys) == (1, "gateway route refused\n")
        forwarded = [(kw["agent_args"], kw["model"], kw["route"].target.canonical) for _, kw in plan.calls]
        assert forwarded == [(["--model", "m", "-p", "hi"], "m", "localhost:8081")] * 2

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_returns_passing_agent_exit_code(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        execute = self._stub_execute(monkeypatch, 5)
        assert self._outcome(["claude", "-p", "hi"], capsys)[0] == 5
        assert self._outcome([*prefix, "claude", "-p", "hi"], capsys)[0] == 5
        assert [call[0][0] for call in execute.calls] == [["/bin/agent", "-p", "hi"]] * 2

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_dispatches_stop_like_direct_form(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stop = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.stop.handle_stop", stop)
        main(["stop"])
        main([*prefix, "stop"])
        assert len(stop.calls) == 2
        assert stop.calls[0][0][0] == stop.calls[1][0][0]

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_dispatches_run_like_direct_form(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.runner.handle_run", run)
        for argv in (["run", "--", "echo", "hi"], [*prefix, "run", "--", "echo", "hi"]):
            with pytest.raises(SystemExit) as exc_info:
                main(argv)
            assert exc_info.value.code == 0
        assert [call[0][0].cmd for call in run.calls] == [["--", "echo", "hi"]] * 2

    @pytest.mark.parametrize(
        "argv",
        [["claude", "--", "--help"], ["run-agent", "--ephemeral", "claude", "--", "--help"]],
    )
    def test_separator_after_agent_still_reaches_the_agent(
        self, argv: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        execute = self._stub_execute(monkeypatch, 0)
        assert self._outcome(argv, capsys)[0] == 0
        assert execute.calls[0][0][0] == ["/bin/agent", "--help"]

    @pytest.mark.parametrize("prefix", _SEPARATOR_PREFIXES)
    def test_leading_separator_warns_about_loopback_agy_gateway_like_direct_form(
        self, prefix: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://localhost:11434")
        self._stub_execute(monkeypatch, 0)
        code, err = self._outcome(["agy", "-p", "hi"], capsys)
        assert code == 0
        assert err.count("bypass the holon-coherence proxy") == 1
        assert self._outcome([*prefix, "agy", "-p", "hi"], capsys) == (code, err)


class TestArgumentErrorsRepeatNoValue:
    @pytest.fixture(autouse=True)
    def _no_command_runs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.handle = Recorder.returning(0)
        for module in ("start", "stop", "metrics", "runner", "ab_test"):
            monkeypatch.setattr(f"holon_coherence.commands.{module}.handle", self.handle)

    def _refused(
        self, argv: list[str], capsys: pytest.CaptureFixture[str], secrets: tuple[str, ...]
    ) -> tuple[int, str]:
        with pytest.raises(SystemExit) as exc_info:
            main(argv)
        captured = capsys.readouterr()
        for secret in secrets:
            assert secret not in captured.out + captured.err
        assert self.handle.calls == []
        assert isinstance(exc_info.value.code, int)
        return exc_info.value.code, captured.err

    @pytest.mark.parametrize(
        "flag", ["--local-llm-base", "--local-llm-endpoint", "--local-llm-b", "--local", "--lo", "--l"]
    )
    @pytest.mark.parametrize("joined", [False, True], ids=["two-words", "equals"])
    @pytest.mark.parametrize(
        "command",
        [["run", "true"], ["ab-test", "-c", "true"], ["start"], ["stop"], ["metrics"]],
        ids=["run", "ab-test", "start", "stop", "metrics"],
    )
    def test_endpoint_flag_before_the_command_is_refused_without_its_value(
        self, command: list[str], joined: bool, flag: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        words = [f"{flag}={SECRET_ENDPOINT}"] if joined else [flag, SECRET_ENDPOINT]
        code, err = self._refused([*words, *command], capsys, ENDPOINT_SECRETS)
        assert code == 1
        assert f"'holon-coherence' does not take {flag}." in err
        assert "Nothing was started and nothing was sent." in err

    @pytest.mark.parametrize(("endpoint", "secrets"), UNUSABLE_ENDPOINTS)
    def test_unusable_endpoint_before_run_is_refused_without_its_parts(
        self, endpoint: str, secrets: tuple[str, ...], capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, err = self._refused(["--local-llm-base", endpoint, "run", "true"], capsys, secrets)
        assert code == 1
        assert "'holon-coherence' does not take --local-llm-base." in err

    @pytest.mark.parametrize(
        ("argv", "shown"),
        [
            ([SECRET_ENDPOINT], "'holon-coherence' cannot read these arguments: <value>\n"),
            (["metrics", SECRET_ENDPOINT], "'holon-coherence' cannot read these arguments: metrics <value>\n"),
            (["metrics", "--local-llm-base", SECRET_ENDPOINT], "arguments: metrics --local-llm-base <value>\n"),
            (["stop", f"--local-llm-base={SECRET_ENDPOINT}"], "arguments: stop <value>\n"),
            (
                ["ab-test", "--rounds", SECRET_ENDPOINT],
                "'holon-coherence ab-test' cannot read these arguments: ab-test --rounds <value>\n",
            ),
            (["strat", "--port", SECRET_ENDPOINT], "arguments: strat --port <value>\n"),
            (["stop", "--bogus", "it's"], "arguments: stop --bogus <value>\n"),
        ],
        ids=["alone", "positional", "unknown-flag", "unknown-flag-equals", "typed-value", "typo", "quote"],
    )
    def test_argument_error_withholds_a_word_that_may_carry_a_secret(
        self, argv: list[str], shown: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, err = self._refused(argv, capsys, ENDPOINT_SECRETS)
        assert code == 2
        assert shown in err
        assert "Each <value> stands for a word that is not repeated because it may carry a secret." in err
        assert "invalid choice" not in err
        assert "unrecognized arguments" not in err

    @pytest.mark.parametrize(
        ("argv", "reason"),
        [
            (["strat"], "holon-coherence: error: argument command: invalid choice: 'strat'"),
            (["stop", "--bogus"], "holon-coherence: error: unrecognized arguments: --bogus"),
            (
                ["ab-test", "--rounds", "x"],
                "holon-coherence ab-test: error: argument --rounds/-n: invalid int value: 'x'",
            ),
        ],
        ids=["typo", "unknown-flag", "typed-value"],
    )
    def test_argument_error_of_plain_words_keeps_the_reason(
        self, argv: list[str], reason: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, err = self._refused(argv, capsys, ())
        assert code == 2
        assert reason in err
        assert "<value>" not in err

    @pytest.mark.parametrize(
        ("argv", "shown"),
        [
            (
                ["claude", "--port", SECRET_ENDPOINT],
                "'holon-coherence claude' cannot read these arguments: claude --port <value>\n",
            ),
            (
                ["claude", f"--port={SECRET_ENDPOINT}"],
                "'holon-coherence claude' cannot read these arguments: claude <value>\n",
            ),
            (["agy", "-p", "hi", "--port", SECRET_ENDPOINT], "arguments: agy -p hi --port <value>\n"),
            (["run-agent", "--port", SECRET_ENDPOINT, "claude"], "arguments: run-agent --port <value> claude\n"),
            (["run-agent", "claude", f"--port={SECRET_ENDPOINT}"], "arguments: run-agent claude <value>\n"),
        ],
        ids=["claude", "claude-equals", "agy", "run-agent", "run-agent-equals"],
    )
    def test_agent_port_error_withholds_a_value_that_may_carry_a_secret(
        self, argv: list[str], shown: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        launch = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", launch)
        code, err = self._refused(argv, capsys, ENDPOINT_SECRETS)
        assert code == 1
        assert shown in err
        assert "Each <value> stands for a word that is not repeated because it may carry a secret." in err
        assert f"Run 'holon-coherence {argv[0]} --help' for the accepted options." in err
        assert launch.calls == []

    @pytest.mark.parametrize(
        ("argv", "reason"),
        [
            (["claude", "--port", "abc"], "Error: Argument to --port must be an integer, got 'abc'.\n"),
            (
                ["claude", "--port", "abc", "-p", "fix the bug"],
                "Error: Argument to --port must be an integer, got 'abc'.\n",
            ),
            (
                ["agy", "--port", "99999", "-p", SECRET_ENDPOINT],
                "Error: Port must be between 1 and 65535, got 99999.\n",
            ),
            (
                ["agy", "--port", "99999", "-p", "set x=1"],
                "Error: Port must be between 1 and 65535, got 99999.\n",
            ),
            (
                ["claude", "--port", "70000", "-p", "set DEBUG=1"],
                "Error: Port must be between 1 and 65535, got 70000.\n",
            ),
            (
                ["claude", "--port", "abc", "-p", "let x = a"],
                "Error: Argument to --port must be an integer, got 'abc'.\n",
            ),
            (
                ["claude", "--port", "abc", "-p", "say abc twice"],
                "Error: Argument to --port must be an integer, got 'abc'.\n",
            ),
            (["run-agent", "claude", "--port"], "Error: Option --port requires an argument.\n"),
        ],
        ids=[
            "plain-value",
            "plain-value-beside-a-prompt",
            "range-beside-a-secret",
            "range-beside-a-prompt-with-equals",
            "range-beside-an-assignment-prompt",
            "plain-value-beside-a-prompt-that-ends-in-it",
            "plain-value-beside-a-prompt-that-holds-it",
            "missing-value",
        ],
    )
    def test_agent_port_error_that_repeats_no_withheld_word_keeps_the_reason(
        self, argv: list[str], reason: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        launch = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.cli.run_agent", launch)
        code, err = self._refused(argv, capsys, ENDPOINT_SECRETS)
        assert (code, err) == (1, reason)
        assert launch.calls == []

    def test_unsupported_agent_name_is_withheld(self, capsys: pytest.CaptureFixture[str]) -> None:
        code, err = self._refused(["run-agent", SECRET_ENDPOINT], capsys, ENDPOINT_SECRETS)
        assert code == 1
        assert "Error: Unsupported agent '<value>'. Supported agents: " in err

    def test_unsupported_plain_agent_name_is_still_shown(self, capsys: pytest.CaptureFixture[str]) -> None:
        code, err = self._refused(["run-agent", "cluade"], capsys, ())
        assert code == 1
        assert "Error: Unsupported agent 'cluade'." in err

    def test_start_still_takes_the_endpoint_flag(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["start", "--local-llm-base", "localhost:8081", "--help"])
        assert exc_info.value.code == 0
        assert "--local-llm-base" in capsys.readouterr().out
        assert self.handle.calls == []
