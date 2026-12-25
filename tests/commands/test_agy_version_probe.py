from __future__ import annotations

import socket
import subprocess
import time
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


@pytest.mark.parametrize("version_answer", ["exec sleep 30", "sleep 30 & wait"], ids=["hanging", "hanging-child"])
def test_hanging_probe_is_killed_with_its_process_group_and_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version_answer: str
) -> None:
    monkeypatch.setattr(f"{PROBE_MODULE}.AGY_VERSION_PROBE_TIMEOUT_SECONDS", 0.3)
    started = time.monotonic()
    refusal = probe_with_answer(tmp_path, version_answer)
    assert time.monotonic() - started < 10
    assert refusal is not None
    assert "gave no answer within 0.3 seconds" in refusal
    assert FIX_TEXT in refusal


def test_missing_binary_is_refused(tmp_path: Path) -> None:
    refusal = agy_version_refusal(str(tmp_path / "missing" / "agy"), {}, CLOSED_PORT)
    assert refusal is not None
    assert "could not be started" in refusal
    assert FIX_TEXT in refusal
