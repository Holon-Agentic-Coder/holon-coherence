from __future__ import annotations

import contextlib
import os
import re
import signal
import socket
import subprocess
from collections.abc import Generator, Mapping
from dataclasses import dataclass

OLDEST_PROVEN_AGY_VERSION: tuple[int, int, int] = (1, 6, 4)
OLDEST_PROVEN_AGY_VERSION_TEXT = ".".join(map(str, OLDEST_PROVEN_AGY_VERSION))
AGY_AUTO_UPDATE_SWITCH = ("AGY_DISABLE_AUTO_UPDATE", "1")
AGY_VARIABLE_PREFIX = "AGY_"
AGY_KEY_VARIABLES: tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "AGY_USER_TOKEN", "HOLON_AGENT_KEY")
PROXY_VARIABLES: tuple[str, ...] = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
NO_PROXY_VARIABLES: tuple[str, ...] = ("NO_PROXY", "no_proxy")
LOOPBACK_NO_PROXY = "localhost,127.0.0.1,::1"
AGY_VERSION_PROBE_TIMEOUT_SECONDS = 5.0
QUOTED_OUTPUT_LIMIT = 80

_VERSION_PATTERN = re.compile(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})")
_REPLACED_VARIABLES = frozenset(name.upper() for name in (*PROXY_VARIABLES, *NO_PROXY_VARIABLES, *AGY_KEY_VARIABLES))
_VERSION_FIX = (
    f"install or update agy to {OLDEST_PROVEN_AGY_VERSION_TEXT} or newer outside the local route, then check that "
    f"'agy --version' prints one version such as {OLDEST_PROVEN_AGY_VERSION_TEXT}"
)


@dataclass(frozen=True)
class AgyProbeContext:
    binary_path: str
    base_env: Mapping[str, str]
    closed_port: int


@contextlib.contextmanager
def reserved_closed_loopback_port() -> Generator[int]:
    # why: a bound socket that never listens accepts no connection and holds the port while agy runs
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        yield reservation.getsockname()[1]


def agy_fail_closed_env(base_env: Mapping[str, str], closed_port: int) -> dict[str, str]:
    env = {
        name: value
        for name, value in base_env.items()
        if name.upper() not in _REPLACED_VARIABLES and not name.upper().startswith(AGY_VARIABLE_PREFIX)
    }
    env.update(dict.fromkeys(PROXY_VARIABLES, f"http://127.0.0.1:{closed_port}"))
    env.update(dict.fromkeys(NO_PROXY_VARIABLES, LOOPBACK_NO_PROXY))
    auto_update_variable, auto_update_disabled = AGY_AUTO_UPDATE_SWITCH
    env[auto_update_variable] = auto_update_disabled
    return env


def parse_agy_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_PATTERN.fullmatch(text.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def _quoted_output(raw: bytes) -> str:
    text = " ".join(raw.decode("utf-8", errors="replace").split())
    if len(text) > QUOTED_OUTPUT_LIMIT:
        text = text[: QUOTED_OUTPUT_LIMIT - 3] + "..."
    return f"'{text}'" if text else "nothing"


def _kill_probe_group(probe: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(probe.pid, signal.SIGKILL)
    # why: a child that left the process group can still hold the output pipes open, and communicate() would then
    # wait for an EOF the group kill can never deliver, so the pipes close before the drain
    for pipe in (probe.stdout, probe.stderr):
        if pipe is not None:
            pipe.close()
    probe.communicate()


def agy_version_refusal(binary_path: str, base_env: Mapping[str, str], closed_port: int) -> str | None:
    probe_command = f"'{binary_path} --version'"
    try:
        # why: a new session lets a timeout kill every process the probe forked, which could hold its output open
        probe = subprocess.Popen(
            [binary_path, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=agy_fail_closed_env(base_env, closed_port),
            start_new_session=True,
        )
    except OSError as error:
        return f"{probe_command} could not be started ({error.strerror or error}); {_VERSION_FIX}"
    try:
        stdout, stderr = probe.communicate(timeout=AGY_VERSION_PROBE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_probe_group(probe)
        return f"{probe_command} gave no answer within {AGY_VERSION_PROBE_TIMEOUT_SECONDS:g} seconds; {_VERSION_FIX}"
    if probe.returncode != 0:
        return (
            f"{probe_command} failed with exit status {probe.returncode} and printed "
            f"{_quoted_output(stderr + stdout)}; {_VERSION_FIX}"
        )
    version = parse_agy_version(stdout.decode("utf-8", errors="replace"))
    if version is None:
        return f"{probe_command} printed {_quoted_output(stdout)} instead of one version; {_VERSION_FIX}"
    if version < OLDEST_PROVEN_AGY_VERSION:
        return (
            f"agy {'.'.join(map(str, version))} is older than {OLDEST_PROVEN_AGY_VERSION_TEXT}, the oldest version "
            f"proven to use the gateway; {_VERSION_FIX}"
        )
    return None
