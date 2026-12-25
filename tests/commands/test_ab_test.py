from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import pytest

from holon_coherence.ab_testing.scorecard import ABComparisonScorecard, ABRunConfig
from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.ab_test import handle, handle_ab_test, register, run_workload_ab_test
from holon_coherence.proxy_capability import capability_document
from tests.commands.test_agy_gateway_route import agy_calls, install_fake_agy
from tests.commands.test_workload_command import ENDPOINT_SECRETS, SECRET_ENDPOINT, UNUSABLE_ENDPOINTS
from tests.recorder import Recorder

RUN_IN_SHELL = subprocess.run
WRAPPER_MISSING_ON_MACOS = "timeout 5 agy -p hi"
COMMANDS_STARTING_AGY = [
    "true\n# step 2\nagy -p hi",
    "echo a#b && agy -p hi",
    "curl http://x/#frag; agy -p hi",
    "# x\\\nagy -p hi",
    '"agy" -p hi',
    "'agy' -p hi",
    "a'g'y -p hi",
    'a"g"y -p hi',
    "a\\gy -p hi",
    "a\\\ngy -p hi",
    "env agy -p hi",
    "sh -c 'agy -p hi'",
    "nohup agy -p hi",
    "nice agy -p hi",
    WRAPPER_MISSING_ON_MACOS,
    "echo $(agy -p hi)",
    "echo `agy -p hi`",
    "printf 'true\\nagy -p hi' | sh",
    "printf 'true\\012agy -p hi' | sh",
    "env -S'agy -p hi'",
    "env -Sagy -p hi",
    "env -vSagy -p hi",
    "env -S'env\\_agy' -p hi",
]
LOOPBACK_GATEWAY = "http://localhost:11434"
BYPASS_WARNING = "bypass the holon-coherence proxy on port 8080"


def test_register_ab_test() -> None:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    ab_parser = register(subparsers)
    assert ab_parser is not None

    args = parser.parse_args(
        [
            "ab-test",
            "--command",
            "pytest tests",
            "--rounds",
            "3",
            "--live",
            "--fail-under-reduction",
            "15.0",
            "--json",
        ]
    )
    assert args.command == "ab-test"
    assert args.workload_cmd == "pytest tests"
    assert args.rounds == 3
    assert args.live is True
    assert args.fail_under_reduction == 15.0
    assert args.json is True
    assert args.handler == handle
    assert args.propagates_exit is True


@pytest.mark.parametrize("flag", ["--local-llm-base", "--local-llm-endpoint", "--local-llm", "--lo", "--l"])
@pytest.mark.parametrize("joined", [False, True], ids=["two-words", "equals"])
@pytest.mark.parametrize("command", [["ab-test", "-c", "echo hi"], ["run"]], ids=["ab-test", "run"])
def test_endpoint_flag_is_refused_without_repeating_its_value(
    command: list[str], joined: bool, flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    words = [f"{flag}={SECRET_ENDPOINT}"] if joined else [flag, SECRET_ENDPOINT]
    with pytest.raises(SystemExit) as exc_info:
        main([*command, *words])
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert f"does not take {flag}." in captured.err
    assert "HOLON_LOCAL_LLM_BASE" in captured.err
    for secret in ENDPOINT_SECRETS:
        assert secret not in captured.out + captured.err


def test_handle_ab_test_no_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    args = argparse.Namespace(
        command="ab-test",
        workload_cmd=None,
        trace_file=None,
        baseline=None,
        optimized=None,
        live=False,
        rounds=1,
        fail_under_reduction=None,
        json=False,
    )
    res = handle(args)
    assert res == 1
    err = capsys.readouterr().err
    assert "One of --command" in err


def test_handle_ab_test_invalid_fail_under(capsys: pytest.CaptureFixture[str]) -> None:
    args = argparse.Namespace(
        command="ab-test",
        workload_cmd="echo test",
        trace_file=None,
        baseline=None,
        optimized=None,
        live=False,
        rounds=1,
        fail_under_reduction="invalid_float",
        json=False,
    )
    res = handle_ab_test(args)
    assert res == 1
    err = capsys.readouterr().err
    assert "must be a valid float" in err


def test_handle_ab_test_success_workload(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    args = argparse.Namespace(
        command="ab-test",
        workload_cmd="echo run",
        trace_file=None,
        baseline=None,
        optimized=None,
        live=False,
        rounds=1,
        fail_under_reduction=10.0,
        json=True,
    )
    mock_scorecard = ABComparisonScorecard(
        total_turns=2,
        token_reduction_pct=25.0,
        passed_threshold=True,
        semantic_parity_verified=True,
    )
    monkeypatch.setattr("holon_coherence.commands.ab_test.run_workload_ab_test", lambda *a, **k: mock_scorecard)
    res = handle(args)
    assert res == 0
    out = capsys.readouterr().out
    assert '"token_reduction_pct": 25.0' in out


def test_run_workload_ab_test_cleans_up_temp_dirs_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_dirs: list[Path] = []
    mock_scorecard = ABComparisonScorecard(
        total_turns=1,
        token_reduction_pct=20.0,
        passed_threshold=True,
        semantic_parity_verified=True,
    )

    def fake_run(_cmd: str, *, shell: bool, env: dict[str, str]) -> SimpleNamespace:
        assert shell is True
        wire_dir = Path(env["WIRE_LOG_DIR"])
        assert wire_dir.is_dir()
        captured_dirs.append(wire_dir)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("holon_coherence.commands.runner.build_proxy_env", lambda *a, **k: {})
    monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", lambda *a, **k: True)
    monkeypatch.setattr("holon_coherence.commands.ab_test.subprocess.run", fake_run)
    monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", lambda *a, **k: [])
    monkeypatch.setattr("holon_coherence.commands.ab_test.evaluate_runs", lambda *a, **k: mock_scorecard)
    result = run_workload_ab_test(ABRunConfig(command="echo ok"))

    assert result is mock_scorecard
    assert len(captured_dirs) == 2
    baseline_dir, optimized_dir = captured_dirs
    assert baseline_dir.name == "baseline"
    assert optimized_dir.name == "optimized"
    assert baseline_dir.parent == optimized_dir.parent
    session_dir = baseline_dir.parent
    assert not baseline_dir.exists()
    assert not optimized_dir.exists()
    assert not session_dir.exists()


def test_run_workload_ab_test_cleans_up_temp_dirs_on_workload_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_dirs: list[Path] = []

    def fake_run(_cmd: str, *, shell: bool, env: dict[str, str]) -> NoReturn:
        assert shell is True
        wire_dir = Path(env["WIRE_LOG_DIR"])
        assert wire_dir.is_dir()
        captured_dirs.append(wire_dir)
        raise RuntimeError("workload crashed")

    evaluate = Recorder()
    monkeypatch.setattr("holon_coherence.commands.runner.build_proxy_env", lambda *a, **k: {})
    monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", lambda *a, **k: True)
    monkeypatch.setattr("holon_coherence.commands.ab_test.subprocess.run", fake_run)
    monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", lambda *a, **k: [])
    monkeypatch.setattr("holon_coherence.commands.ab_test.evaluate_runs", evaluate)
    with pytest.raises(RuntimeError, match="workload crashed"):
        run_workload_ab_test(ABRunConfig(command="echo fail"))

    assert evaluate.calls == []

    assert len(captured_dirs) == 1
    wire_dir = captured_dirs[0]
    assert not wire_dir.exists()
    assert not wire_dir.parent.exists()


def _workload_args(command: str) -> argparse.Namespace:
    return argparse.Namespace(
        command="ab-test",
        workload_cmd=command,
        trace_file=None,
        baseline=None,
        optimized=None,
        live=False,
        rounds=1,
        fail_under_reduction=None,
        json=True,
    )


CALLER_ANTHROPIC_KEYS = {"ANTHROPIC_API_KEY": "sk-ant-real", "ANTHROPIC_AUTH_TOKEN": "tok-real"}


class TestWorkloadLocalRoute:
    @pytest.fixture(autouse=True)
    def _isolated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("HOLON_LOCAL_LLM_BASE", "HOLON_PROXY_PORT", "AGY_LLM_GATEWAY_URL"):
            monkeypatch.delenv(var, raising=False)
        self.set_mode = Recorder.returning(True)
        self.run = Recorder.returning(SimpleNamespace(returncode=0))
        monkeypatch.setattr("holon_coherence.commands.runner.build_proxy_env", lambda *a, **k: {})
        monkeypatch.setattr("holon_coherence.commands.ab_test.set_proxy_mode", self.set_mode)
        monkeypatch.setattr("holon_coherence.commands.ab_test.subprocess.run", self.run)
        monkeypatch.setattr("holon_coherence.commands.ab_test.load_transactions_from_path", lambda *a, **k: [])
        scorecard = ABComparisonScorecard(
            total_turns=1, token_reduction_pct=20.0, passed_threshold=True, semantic_parity_verified=True
        )
        monkeypatch.setattr("holon_coherence.commands.ab_test.evaluate_runs", lambda *a, **k: scorecard)
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )

    @pytest.mark.parametrize(
        "command",
        [
            "agy -p hi",
            "FOO=1 antigravity -p hi",
            "cd /tmp && agy -p hi",
            "echo x | /usr/local/bin/agy",
            "echo 'unterminated ; agy",
            "env -i agy -p hi",
            "env -u HOME agy -p hi",
            "time -p agy -p hi",
            ">log agy -p hi",
            "2>err agy -p hi",
            "echo x 2>&1 | >>log agy",
            "exec -a name agy -p hi",
            "echo x;>log agy",
            "echo x&&>log agy",
            ">|log agy -p hi",
        ],
    )
    def test_declared_endpoint_refuses_agy_workload_before_anything_starts(
        self, command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args(command)) == 1
        err = capsys.readouterr().err
        assert "through 'holon-coherence ab-test'" in err
        assert "Nothing was started and nothing was sent." in err
        assert self.set_mode.calls == []
        assert self.run.calls == []

    @pytest.mark.parametrize(
        ("command", "variable", "expected"),
        [
            ("claude -p hi", "ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081"),
            ("true\n# step 2\nclaude -p hi", "ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081"),
            ("echo $(true)#x; claude", "ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081"),
            *(
                (command, "ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081")
                for command in (
                    'x="$(echo "see #12")"; claude -p "$x"',
                    'claude -p "$(printf "don\'t stop")"',
                    "l=${l%% #*}; claude -p hi",
                    'x="$(echo "a # b")"; claude -p hi',
                    "x=${x:-a # b}; claude -p hi",
                    "cat <<EOF\nit's\nEOF\nclaude -p hi",
                )
            ),
            ("cd /tmp && codex exec hi", "OPENAI_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081/v1"),
        ],
    )
    @pytest.mark.parametrize(
        "preset", ["", "http://127.0.0.1:8080/holon-local/127.0.0.1:9999"], ids=["clean", "hostile"]
    )
    def test_declared_endpoint_names_the_server_in_both_arms(
        self, monkeypatch: pytest.MonkeyPatch, command: str, variable: str, expected: str, preset: str
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        if preset:
            monkeypatch.setenv(variable, preset)
        assert handle_ab_test(_workload_args(command)) == 0
        assert [call[1]["env"][variable] for call in self.run.calls] == [expected, expected]

    def test_older_proxy_is_refused_before_either_arm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: None)
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.is_port_in_use", Recorder.returning(True))
        with pytest.raises(CommandExit) as exc_info:
            handle_ab_test(_workload_args("claude -p hi"))
        assert "stop it with `holon-coherence stop`, then run `holon-coherence start --build`" in (
            exc_info.value.message or ""
        )
        assert self.set_mode.calls == []
        assert self.run.calls == []

    def test_without_endpoint_the_proxy_is_not_asked_and_env_is_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
        probe = Recorder.returning(None)
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.fetch_capability", probe)
        assert handle_ab_test(_workload_args("claude -p hi")) == 0
        assert probe.calls == []
        assert all("ANTHROPIC_BASE_URL" not in call[1]["env"] for call in self.run.calls)

    @staticmethod
    def _caller_key(monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("HOLON_AGENT_KEY", "HOLON_LOCAL_LLM_ENDPOINT", "ANTHROPIC_BASE_URL"):
            monkeypatch.delenv(var, raising=False)
        for var, value in CALLER_ANTHROPIC_KEYS.items():
            monkeypatch.setenv(var, value)

    @pytest.mark.parametrize(
        ("endpoint", "command"),
        [
            (None, "claude -p hi"),
            ("localhost", "claude -p hi"),
            ("localhost:11434", "python x.py"),
            ("localhost:11434", "cd /tmp && make"),
            ("localhost:11434", "codex exec hi"),
            ("localhost:11434", "opencode run hi"),
            ("localhost:11434", "pi -p hi"),
        ],
        ids=["no-endpoint", "portless", "python", "make", "codex", "opencode", "pi"],
    )
    def test_cloud_traffic_keeps_the_callers_key_in_both_arms(
        self, monkeypatch: pytest.MonkeyPatch, endpoint: str | None, command: str
    ) -> None:
        self._caller_key(monkeypatch)
        if endpoint:
            monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        assert handle_ab_test(_workload_args(command)) == 0
        assert len(self.run.calls) == 2
        for call in self.run.calls:
            env = call[1]["env"]
            assert {var: env[var] for var in CALLER_ANTHROPIC_KEYS} == CALLER_ANTHROPIC_KEYS
            assert "holon-local" not in env.get("ANTHROPIC_BASE_URL", "")

    @pytest.mark.parametrize("command", ["claude -p hi", "cd /tmp && claude -p hi"])
    @pytest.mark.parametrize("agent_key", [None, "holon-key"])
    def test_named_local_route_never_carries_the_callers_key_in_either_arm(
        self, monkeypatch: pytest.MonkeyPatch, command: str, agent_key: str | None
    ) -> None:
        self._caller_key(monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        if agent_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", agent_key)
        assert handle_ab_test(_workload_args(command)) == 0
        assert len(self.run.calls) == 2
        for call in self.run.calls:
            env = call[1]["env"]
            assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080/holon-local/localhost:11434"
            assert env["ANTHROPIC_API_KEY"] == env["ANTHROPIC_AUTH_TOKEN"] == (agent_key or "sk-ant-local")
            assert not {"sk-ant-real", "tok-real"} & set(env.values())

    def test_declared_endpoint_refuses_agy_as_an_argument(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args("echo agy")) == 1
        err = capsys.readouterr().err
        assert "the workload command contains the letters 'agy'" in err
        assert "write it without these letters" in err
        assert "Nothing was started and nothing was sent." in err
        assert "holon-coherence agy --local-llm-base localhost:8081 --model <id>" in err
        assert self.set_mode.calls == []
        assert self.run.calls == []

    @staticmethod
    def _fake_agy_in_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        bin_dir = install_fake_agy(tmp_path).parent
        fake_curl = bin_dir / "curl"
        fake_curl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_curl.chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.defpath}")
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("holon_coherence.commands.ab_test.subprocess.run", RUN_IN_SHELL)

    @pytest.mark.parametrize("command", COMMANDS_STARTING_AGY)
    def test_command_starts_the_fake_agy_in_both_arms_without_endpoint(
        self, command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if command == WRAPPER_MISSING_ON_MACOS and shutil.which("timeout", path=os.defpath) is None:
            pytest.skip("timeout is not installed")
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        assert handle_ab_test(_workload_args(command)) == 0
        assert agy_calls(tmp_path) == ["-p hi", "-p hi"]

    @pytest.mark.parametrize("command", COMMANDS_STARTING_AGY)
    def test_command_never_starts_the_fake_agy_with_endpoint(
        self, command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args(command)) == 1
        assert "Nothing was started and nothing was sent." in capsys.readouterr().err
        assert agy_calls(tmp_path) == []
        assert self.set_mode.calls == []

    @pytest.mark.parametrize("command", COMMANDS_STARTING_AGY)
    def test_command_starting_agy_warns_once_with_loopback_gateway(
        self, command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        if command == WRAPPER_MISSING_ON_MACOS and shutil.which("timeout", path=os.defpath) is None:
            pytest.skip("timeout is not installed")
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", LOOPBACK_GATEWAY)
        assert handle_ab_test(_workload_args(command)) == 0
        assert capsys.readouterr().err.count(BYPASS_WARNING) == 1
        assert agy_calls(tmp_path) == ["-p hi", "-p hi"]

    def test_mixed_case_name_is_refused_with_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args("AgY -p hi")) == 1
        assert "Nothing was started and nothing was sent." in capsys.readouterr().err
        assert agy_calls(tmp_path) == []
        assert self.set_mode.calls == []

    # why: the name starts the fake only on a file system that ignores letter case, so the call log is not checked.
    def test_mixed_case_name_warns_once_with_loopback_gateway(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", LOOPBACK_GATEWAY)
        assert handle_ab_test(_workload_args("AgY -p hi")) == 0
        assert capsys.readouterr().err.count(BYPASS_WARNING) == 1

    def test_harmless_word_with_the_letters_is_refused_with_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args("echo agyle")) == 1
        err = capsys.readouterr().err
        assert "contains the letters 'agy'" in err
        assert "write it without these letters" in err
        assert agy_calls(tmp_path) == []
        assert self.set_mode.calls == []

    def test_harmless_word_with_the_letters_warns_once_with_loopback_gateway(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", LOOPBACK_GATEWAY)
        assert handle_ab_test(_workload_args("echo agyle")) == 0
        assert capsys.readouterr().err.count(BYPASS_WARNING) == 1
        assert agy_calls(tmp_path) == []

    def test_command_without_the_letters_runs_in_both_arms_with_endpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args("echo hi")) == 0
        assert [call[0][0] for call in self.set_mode.calls] == ["baseline", "optimized"]
        assert agy_calls(tmp_path) == []

    def test_command_without_the_letters_does_not_warn_with_loopback_gateway(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._fake_agy_in_shell(tmp_path, monkeypatch)
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", LOOPBACK_GATEWAY)
        assert handle_ab_test(_workload_args("echo hi")) == 0
        assert "bypass" not in capsys.readouterr().err
        assert [call[0][0] for call in self.set_mode.calls] == ["baseline", "optimized"]
        assert agy_calls(tmp_path) == []

    @pytest.mark.parametrize("command", ["echo 'x", 'echo "x', "echo x\\", "$'\\x65cho' hi"])
    def test_unreadable_command_is_refused_with_endpoint(
        self, command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args(command)) == 1
        err = capsys.readouterr().err
        assert "cannot read the workload command reliably" in err
        assert "Nothing was started and nothing was sent." in err
        assert self.set_mode.calls == []
        assert self.run.calls == []

    def test_unreadable_command_without_endpoint_warns_and_runs_both_variants(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://localhost:11434")
        assert handle_ab_test(_workload_args("echo 'x")) == 0
        assert capsys.readouterr().err.count("bypass the holon-coherence proxy on port 8080") == 1
        assert [call[0][0] for call in self.run.calls] == ["echo 'x", "echo 'x"]

    @pytest.mark.parametrize(
        "command",
        [
            "echo hi # don't",
            "echo hi \\\n# don't",
            "cut -d$'\\t' -f1",
            "echo a#b",
            "cat <<EOF\nit's\nEOF",
            'echo "$(echo "it\'s")"',
        ],
    )
    def test_command_not_naming_agy_runs_in_both_arms_with_endpoint(
        self, command: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        assert handle_ab_test(_workload_args(command)) == 0
        assert [call[0][0] for call in self.run.calls] == [command, command]

    @pytest.mark.parametrize("command", ["agy -p hi", "echo agy", "echo agyle", "echo 'x"])
    @pytest.mark.parametrize(("endpoint", "secrets"), [(SECRET_ENDPOINT, ENDPOINT_SECRETS), *UNUSABLE_ENDPOINTS])
    def test_no_refusal_repeats_an_endpoint_secret(
        self,
        endpoint: str,
        secrets: tuple[str, ...],
        command: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        assert handle_ab_test(_workload_args(command)) == 1
        captured = capsys.readouterr()
        assert "Nothing was started and nothing was sent." in captured.err
        for secret in secrets:
            assert secret not in captured.out + captured.err
        assert self.set_mode.calls == []
        assert self.run.calls == []

    def test_refusal_still_shows_a_well_formed_host_and_port(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "host:8081")
        assert handle_ab_test(_workload_args("agy -p hi")) == 1
        err = capsys.readouterr().err
        assert "the local model server 'host:8081' through 'holon-coherence ab-test'" in err
        assert "holon-coherence agy --local-llm-base host:8081 --model <id>" in err

    @pytest.mark.parametrize(("gateway_port", "warnings"), [(9191, 0), (8080, 1)])
    def test_configured_proxy_port_decides_the_warning_and_receives_the_mode(
        self, gateway_port: int, warnings: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9191")
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", f"http://localhost:{gateway_port}")
        assert handle_ab_test(_workload_args("agy -p hi")) == 0
        assert capsys.readouterr().err.count("bypass the holon-coherence proxy on port 9191") == warnings
        assert [call[1]["port"] for call in self.set_mode.calls] == [9191, 9191]

    @pytest.mark.parametrize("command", ["agy -p hi", "echo agy > log", "true\n# step 2\nagy", "sh -c 'agy'"])
    def test_loopback_gateway_without_endpoint_warns_once_and_runs_both_variants(
        self, command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://u:secret@localhost:11434")
        assert handle_ab_test(_workload_args(command)) == 0
        err = capsys.readouterr().err
        assert err.count("bypass the holon-coherence proxy on port 8080") == 1
        assert "secret" not in err
        assert len(self.run.calls) == 2
        assert [call[0][0] for call in self.set_mode.calls] == ["baseline", "optimized"]

    def test_ambiguous_gateway_address_is_described_in_the_warning(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://localhost:1234#5678@host:8081")
        assert handle_ab_test(_workload_args("agy -p hi")) == 0
        err = capsys.readouterr().err
        assert err.count(BYPASS_WARNING) == 1
        assert "a value that cannot be read as an address" in err
        assert "1234" not in err
        assert "5678" not in err

    @pytest.mark.parametrize(
        ("command", "gateway_url"),
        [
            ("agy -p hi", "https://gateway.example.com"),
            ("claude -p hi", "http://localhost:11434"),
            ("echo hi > log", "http://localhost:11434"),
        ],
    )
    def test_non_loopback_gateway_or_other_program_does_not_warn(
        self, command: str, gateway_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", gateway_url)
        assert handle_ab_test(_workload_args(command)) == 0
        assert "bypass" not in capsys.readouterr().err
        assert len(self.run.calls) == 2
