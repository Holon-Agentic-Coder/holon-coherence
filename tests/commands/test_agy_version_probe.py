from __future__ import annotations

import contextlib
import os
import select
import signal
import socket
import subprocess
from pathlib import Path
from typing import Any, ClassVar

import pytest

from holon_coherence.commands.agy_version_probe import (
    LOOPBACK_NO_PROXY,
    agy_fail_closed_env,
    agy_version_refusal,
    parse_agy_version,
    reserved_closed_loopback_port,
)
from tests.commands.test_agy_gateway_route import agy_calls, install_fake_agy

PROBE_MODULE = "holon_coherence.commands.agy_version_probe"
CLOSED_PORT = 9
CLOSED_PROXY = f"http://127.0.0.1:{CLOSED_PORT}"
HOSTILE_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "AGY_LLM_GATEWAY_URL": "https://cloud.example",
    "AGY_LLM_GATEWAY_PROXY_URL": "http://proxy.example:3128",
    "AGY_LLM_GATEWAY_API_KEY": "cloud-key",
    "AGY_SHARED_SERVER": "1",
    "AGY_DISABLE_AUTO_UPDATE": "0",
    "agy_lower_case_switch": "1",
    "HTTP_PROXY": "http://proxy.example:3128",
    "HTTPS_PROXY": "http://proxy.example:3128",
    "ALL_PROXY": "socks5://proxy.example:1080",
    "http_proxy": "http://proxy.example:3128",
    "https_proxy": "http://proxy.example:3128",
    "all_proxy": "socks5://proxy.example:1080",
    "Http_Proxy": "http://mixed-case.example:3128",
    "NO_PROXY": "*",
    "no_proxy": ".google.com,.googleapis.com",
    "GEMINI_API_KEY": "real-gemini-key",
    "GOOGLE_API_KEY": "real-google-key",
    "AGY_USER_TOKEN": "real-agy-token",
    "HOLON_AGENT_KEY": "real-holon-key",
}
EXPECTED_FAIL_CLOSED_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "HTTP_PROXY": CLOSED_PROXY,
    "HTTPS_PROXY": CLOSED_PROXY,
    "ALL_PROXY": CLOSED_PROXY,
    "http_proxy": CLOSED_PROXY,
    "https_proxy": CLOSED_PROXY,
    "all_proxy": CLOSED_PROXY,
    "NO_PROXY": LOOPBACK_NO_PROXY,
    "no_proxy": LOOPBACK_NO_PROXY,
    "AGY_DISABLE_AUTO_UPDATE": "1",
}
FIX_TEXT = "install or update agy to 1.6.4 or newer outside the local route"
FAKE_PROBE_LIFETIME_SECONDS = 300
OUTPUT_CLOSES_AFTER_KILL_SECONDS = 5.0


class RecordedProbe:
    calls: ClassVar[list[tuple[tuple[Any, ...], dict[str, Any]]]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        RecordedProbe.calls.append((args, kwargs))
        self.pid = 0
        self.returncode = 0

    def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
        return b"1.6.4\n", b""


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))


def probe_with_answer(tmp_path: Path, version_answer: str) -> str | None:
    binary = install_fake_agy(tmp_path, version_answer=version_answer)
    return agy_version_refusal(str(binary), {"PATH": "/usr/bin:/bin"}, CLOSED_PORT)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1.6.4", (1, 6, 4)), ("v1.10.0", (1, 10, 0)), (" 2.0.1\n", (2, 0, 1)), ("1.6", None), ("1.6.4-rc1", None)],
)
def test_parse_agy_version_accepts_only_three_part_versions(text: str, expected: tuple[int, int, int] | None) -> None:
    assert parse_agy_version(text) == expected


def test_fail_closed_env_replaces_every_hostile_value() -> None:
    assert agy_fail_closed_env(HOSTILE_ENV, CLOSED_PORT) == EXPECTED_FAIL_CLOSED_ENV


def test_reserved_port_refuses_connections_and_is_released_on_exit() -> None:
    with reserved_closed_loopback_port() as port:
        assert 0 < port < 65536
        # why: Linux refuses a connection to a bound socket that never listens, macOS lets it time out
        with pytest.raises((ConnectionRefusedError, TimeoutError)):
            socket.create_connection(("127.0.0.1", port), timeout=1.0)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as competitor, pytest.raises(OSError):
            competitor.bind(("127.0.0.1", port))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reuse:
        reuse.bind(("127.0.0.1", port))


def test_probe_runs_only_version_without_shell_in_the_exact_fail_closed_env(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordedProbe.calls = []
    monkeypatch.setattr(f"{PROBE_MODULE}.subprocess.Popen", RecordedProbe)
    assert agy_version_refusal("/opt/agy/bin/agy", HOSTILE_ENV, CLOSED_PORT) is None
    ((args, kwargs),) = RecordedProbe.calls
    assert args == (["/opt/agy/bin/agy", "--version"],)
    assert kwargs == {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": EXPECTED_FAIL_CLOSED_ENV,
        "start_new_session": True,
    }


@pytest.mark.parametrize("version_answer", ["printf '1.6.4\\n'", "printf 'v1.7.0\\n'"], ids=["1.6.4", "v1.7.0"])
def test_plain_file_printing_a_proven_version_is_accepted(tmp_path: Path, version_answer: str) -> None:
    assert probe_with_answer(tmp_path, version_answer) is None
    assert agy_calls(tmp_path) == ["--version"]


def test_link_to_a_self_updated_plain_file_is_accepted(tmp_path: Path) -> None:
    binary = install_fake_agy(tmp_path, version_answer="printf 'v1.7.0\\n'")
    link_dir = tmp_path / "links"
    link_dir.mkdir()
    (link_dir / "agy").symlink_to(binary)
    assert agy_version_refusal(str(link_dir / "agy"), {"PATH": "/usr/bin:/bin"}, CLOSED_PORT) is None
    assert agy_calls(tmp_path) == ["--version"]


@pytest.mark.parametrize(
    ("version_answer", "reason"),
    [
        ("printf '1.6.3\\n'", "agy 1.6.3 is older than 1.6.4"),
        ("printf 'agy version 1.6.4\\n'", "printed 'agy version 1.6.4' instead of one version"),
        ("printf '1.6.4\\n1.6.5\\n'", "printed '1.6.4 1.6.5' instead of one version"),
        ("printf '1.6.4\\n' >&2", "printed nothing instead of one version"),
        ("printf ''", "printed nothing instead of one version"),
        ("echo 'not signed in' >&2; exit 3", "failed with exit status 3 and printed 'not signed in'"),
    ],
    ids=["old", "extra-text", "two-lines", "stderr-only", "empty", "failing"],
)
def test_each_bad_answer_is_refused_with_its_own_reason(tmp_path: Path, version_answer: str, reason: str) -> None:
    refusal = probe_with_answer(tmp_path, version_answer)
    assert refusal is not None
    assert reason in refusal
    assert FIX_TEXT in refusal
    assert agy_calls(tmp_path) == ["--version"]


def test_long_output_is_quoted_shortened(tmp_path: Path) -> None:
    refusal = probe_with_answer(tmp_path, "printf 'x%.0s' $(seq 1 500)")
    assert refusal is not None
    assert f"printed '{'x' * 77}...'" in refusal


def _assert_process_group_dead(pgid: int, pids: tuple[int, ...]) -> None:
    for _ in range(500):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            break
        except PermissionError:
            # why: macOS answers EPERM while the group holds only zombies that still await reaping
            pass
        select.select([], [], [], 0.01)
    with pytest.raises(ProcessLookupError):
        os.killpg(pgid, 0)
    for pid in pids:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


@pytest.mark.parametrize("mode", ["hanging", "hanging-child"])
def test_hanging_probe_is_killed_with_its_process_group_and_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    parent_pid_file = tmp_path / "parent.pid"
    child_pid_file = tmp_path / "child.pid"
    outlived_file = tmp_path / "outlived"
    if mode == "hanging":
        version_answer = (
            f'printf "%s\\n" "$$" > "{parent_pid_file}.tmp" && mv "{parent_pid_file}.tmp" "{parent_pid_file}"; '
            f"printf 'ready\\n'; exec sleep {FAKE_PROBE_LIFETIME_SECONDS}"
        )
    else:
        version_answer = (
            f'printf "%s\\n" "$$" > "{parent_pid_file}.tmp" && mv "{parent_pid_file}.tmp" "{parent_pid_file}"; '
            f'(sleep {FAKE_PROBE_LIFETIME_SECONDS}; : > "{outlived_file}") & '
            f'printf "%s\\n" "$!" > "{child_pid_file}.tmp"; '
            f'mv "{child_pid_file}.tmp" "{child_pid_file}"; printf "ready\\n"; wait'
        )

    real_popen = subprocess.Popen
    observed_pids: dict[str, int] = {}
    started: list[subprocess.Popen[bytes]] = []

    class _TimeoutAfterReadyPopen:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._proc: Any = real_popen(*args, **kwargs)
            self._timed_out = False
            started.append(self._proc)

        @property
        def pid(self) -> int:
            return self._proc.pid

        @property
        def returncode(self) -> int | None:
            return self._proc.returncode

        def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
            if timeout is not None and not self._timed_out:
                self._timed_out = True
                assert self._proc.stdout is not None
                assert self._proc.stdout.readline() == b"ready\n"
                parent_pid = int(parent_pid_file.read_text(encoding="utf-8").strip())
                assert parent_pid == self._proc.pid
                assert os.getpgid(parent_pid) == self._proc.pid
                observed_pids["parent"] = parent_pid
                if mode == "hanging-child":
                    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
                    assert os.getpgid(child_pid) == self._proc.pid
                    os.kill(child_pid, 0)
                    observed_pids["child"] = child_pid
                raise subprocess.TimeoutExpired(self._proc.args, timeout)
            # why: a process that outlives the kill keeps the output open, so the deadline turns it into an error
            return self._proc.communicate(timeout=OUTPUT_CLOSES_AFTER_KILL_SECONDS)

    monkeypatch.setattr(f"{PROBE_MODULE}.subprocess.Popen", _TimeoutAfterReadyPopen)
    try:
        refusal = probe_with_answer(tmp_path, version_answer)
        assert refusal is not None
        assert "gave no answer within" in refusal
        assert FIX_TEXT in refusal
        (probe,) = started
        assert probe.returncode == -signal.SIGKILL
        assert not outlived_file.exists()
        parent_pid = observed_pids["parent"]
        expected_pids = (parent_pid, observed_pids["child"]) if mode == "hanging-child" else (parent_pid,)
        _assert_process_group_dead(parent_pid, expected_pids)
    finally:
        for probe in started:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(probe.pid, signal.SIGKILL)
            probe.communicate()


def test_missing_binary_is_refused(tmp_path: Path) -> None:
    refusal = agy_version_refusal(str(tmp_path / "missing" / "agy"), {}, CLOSED_PORT)
    assert refusal is not None
    assert "could not be started" in refusal
    assert FIX_TEXT in refusal
