from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.commands import web_token
from holon_coherence.container import docker_run_args
from holon_coherence.container.docker_run_args import (
    CAP_DROP_ALL_ARG,
    DEFAULT_IMAGE,
    MEMORY_LIMIT_ARG,
    NO_NEW_PRIVILEGES_ARG,
    PIDS_LIMIT_ARG,
    READ_ONLY_ROOT_ARG,
    TMPFS_FLAG,
    ProxyLifecycleConfig,
    _build_docker_run_args,
)

DETACHED_HEAD = ["docker", "run", "-d", "--init"]
FOREGROUND_HEAD = ["docker", "run", "--rm", "--init"]
DEFAULT_TAIL = [DEFAULT_IMAGE, "start", "--port", "8080"]
WEB_TAIL = [*DEFAULT_TAIL, "--web", "--web-port", "8081"]
HARDENING_FLAGS = [
    CAP_DROP_ALL_ARG,
    NO_NEW_PRIVILEGES_ARG,
    MEMORY_LIMIT_ARG,
    PIDS_LIMIT_ARG,
    READ_ONLY_ROOT_ARG,
    TMPFS_FLAG,
]
LITERAL_FLAGS = [
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--memory=1g",
    "--pids-limit=512",
    "--read-only",
    "--tmpfs",
]


def _config(tmp_path: Path, **overrides: Any) -> ProxyLifecycleConfig:
    fields: dict[str, Any] = {
        "container_name": "hardening-box",
        "passive": True,
        "ca_dir": str(tmp_path / "ca"),
        "cache_dir": str(tmp_path / "cache"),
        "logs_dir": str(tmp_path / "logs"),
    }
    fields.update(overrides)
    return ProxyLifecycleConfig(**fields)


@pytest.fixture(autouse=True)
def _pin_non_linux_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")


def test_hardening_flag_constants_match_docker_literals() -> None:
    assert HARDENING_FLAGS == LITERAL_FLAGS


@dataclass(frozen=True)
class HardeningCase:
    head: list[str]
    tail: list[str]
    overrides: dict[str, Any] = field(default_factory=dict)
    web_port: int | None = None
    platform: str | None = None


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(HardeningCase(DETACHED_HEAD, DEFAULT_TAIL), id="detached"),
        pytest.param(HardeningCase(FOREGROUND_HEAD, DEFAULT_TAIL, {"detach": False}), id="foreground"),
        pytest.param(HardeningCase(DETACHED_HEAD, WEB_TAIL, web_port=9191), id="web-port"),
        pytest.param(HardeningCase(DETACHED_HEAD, DEFAULT_TAIL, platform="linux"), id="linux-user"),
    ],
)
def test_hardening_flags_sit_between_init_and_image(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: HardeningCase
) -> None:
    if case.platform is not None:
        monkeypatch.setattr(sys, "platform", case.platform)
        monkeypatch.setattr(os, "getuid", lambda: 1001, raising=False)
        monkeypatch.setattr(os, "getgid", lambda: 127, raising=False)

    cmd = _build_docker_run_args(_config(tmp_path, **case.overrides), 8080, case.web_port)

    assert cmd[:4] == case.head
    assert cmd[-len(case.tail) :] == case.tail
    init_idx = cmd.index("--init")
    image_idx = cmd.index(DEFAULT_IMAGE)
    for flag in LITERAL_FLAGS:
        assert cmd.count(flag) == (2 if flag == "--tmpfs" else 1)
        assert init_idx < cmd.index(flag) < image_idx
    tmpfs_specs = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--tmpfs"]
    assert tmpfs_specs == ["/tmp:rw,nosuid,size=64m", "/home/mitmproxy/.holon:rw,nosuid,size=64m"]
    assert "--privileged" not in cmd
    assert not any(arg.startswith("--cap-add") for arg in cmd)
    hardening_args = docker_run_args._container_hardening_args()
    assert cmd[len(case.head) : len(case.head) + len(hardening_args)] == hardening_args
    if case.platform == "linux":
        assert cmd[cmd.index("--user") + 1] == "1001:127"
    else:
        assert "--user" not in cmd


def test_web_token_path_is_writable_under_read_only_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cmd = _build_docker_run_args(_config(tmp_path), 8080, 9191)
    assert cmd[-len(WEB_TAIL) :] == WEB_TAIL
    assert READ_ONLY_ROOT_ARG in cmd
    writable_roots = [cmd[i + 1].split(":", 1)[0] for i, arg in enumerate(cmd) if arg == "--tmpfs"]

    monkeypatch.setenv("HOME", "/home/mitmproxy")
    container_token_path = os.path.expanduser("~/.holon/web-token")
    assert web_token.WEB_TOKEN_PATH.endswith("/.holon/web-token")
    assert any(container_token_path.startswith(root + "/") for root in writable_roots)
    assert f"{tmp_path / 'cache'}:/home/mitmproxy/.holon/cache" in cmd


def test_declared_local_model_is_one_env_pair_before_image(tmp_path: Path) -> None:
    cmd = _build_docker_run_args(_config(tmp_path, local_model="qwen-x"), 8080, None)
    assert cmd.count("HOLON_LOCAL_MODEL=qwen-x") == 1
    env_index = cmd.index("HOLON_LOCAL_MODEL=qwen-x")
    assert cmd[env_index - 1] == "-e"
    assert env_index < cmd.index(DEFAULT_IMAGE)


@pytest.mark.parametrize("local_model", [None, ""])
def test_absent_local_model_adds_no_env(tmp_path: Path, local_model: str | None) -> None:
    cmd = _build_docker_run_args(_config(tmp_path, local_model=local_model), 8080, None)
    assert not any("HOLON_LOCAL_MODEL" in token for token in cmd)
