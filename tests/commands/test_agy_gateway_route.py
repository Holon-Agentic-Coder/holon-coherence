from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.commands.agy_gateway_route import (
    AGY_GATEWAY_PLACEHOLDER_KEY,
    AgyGatewayRoute,
    agy_argument_conflict,
    endpoint_reachable_from_host,
    installed_agy_version,
    parse_agy_version,
    plan_agy_gateway_route,
)
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.commands.start import plan_local_llm_route
from holon_coherence.host_local import LocalTarget
from tests.recorder import Recorder

GATEWAY_MODULE = "holon_coherence.commands.agy_gateway_route"
FAKE_AGY_SCRIPT = "#!/bin/sh\nexit 99\n"
EXPECTED_GATEWAY_ENV = {
    "AGY_LLM_GATEWAY_URL": "http://127.0.0.1:8080",
    "AGY_LLM_GATEWAY_API_KEY": AGY_GATEWAY_PLACEHOLDER_KEY,
    "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai",
    "AGY_LLM_GATEWAY_MODELS": "qwen-x",
    "AGY_DISABLE_AUTO_UPDATE": "1",
}


def install_fake_agy(root: Path, version: str | None = "1.6.4", binary_name: str = "agy") -> Path:
    install_dir = root / "agy-install"
    bin_dir = install_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary = bin_dir / binary_name
    binary.write_text(FAKE_AGY_SCRIPT, encoding="utf-8")
    binary.chmod(0o755)
    if version is not None:
        (install_dir / "package.json").write_text(json.dumps({"name": "agy", "version": version}), encoding="utf-8")
    return binary


def local_route(base: str = "localhost:8081") -> LocalLlmRoute:
    route = plan_local_llm_route(base, detect_addrs_fn=lambda: ())
    assert route is not None
    return route


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))


@pytest.fixture
def host_reaches_endpoint(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    reach = Recorder.returning(True)
    monkeypatch.setattr(f"{GATEWAY_MODULE}.endpoint_reachable_from_host", reach)
    return reach


def test_env_overrides_hold_exactly_the_gateway_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_AGENT_KEY", "real-secret-key")
    overrides = AgyGatewayRoute(port=8080, model="qwen-x").env_overrides()
    assert overrides == EXPECTED_GATEWAY_ENV
    assert "real-secret-key" not in overrides.values()


@pytest.mark.parametrize(
    ("agent_args", "expected_tail"),
    [
        ([], []),
        (["-p", "x"], ["-p", "x"]),
        (["--", "-p", "x"], ["-p", "x"]),
        (["--", "--", "x"], ["--", "x"]),
        (["--model", "qwen-x", "-p", "x"], ["-p", "x"]),
        (["-p", "x", "--model=qwen-x", "-m", "qwen-x"], ["-p", "x"]),
    ],
)
def test_launch_command_passes_model_and_no_server_first(agent_args: list[str], expected_tail: list[str]) -> None:
    command = AgyGatewayRoute(port=8080, model="qwen-x").launch_command("/opt/agy", agent_args)
    assert command == ["/opt/agy", "--model", "qwen-x", "--no-server", *expected_tail]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1.6.4", (1, 6, 4)), ("v1.10.0", (1, 10, 0)), (" 2.0.1\n", (2, 0, 1)), ("1.6", None), ("1.6.4-rc1", None)],
)
def test_parse_agy_version_accepts_only_three_part_versions(text: str, expected: tuple[int, int, int] | None) -> None:
    assert parse_agy_version(text) == expected


def test_installed_version_is_read_from_package_json(tmp_path: Path) -> None:
    assert installed_agy_version(str(install_fake_agy(tmp_path, "1.7.2"))) == (1, 7, 2)


def test_installed_version_follows_a_symlinked_binary(tmp_path: Path) -> None:
    binary = install_fake_agy(tmp_path, "1.6.4")
    link_dir = tmp_path / "links"
    link_dir.mkdir()
    (link_dir / "agy").symlink_to(binary)
    assert installed_agy_version(str(link_dir / "agy")) == (1, 6, 4)


def test_installed_version_falls_back_to_the_bundled_changelog(tmp_path: Path) -> None:
    binary = install_fake_agy(tmp_path, version=None)
    (binary.parent.parent / "CHANGELOG.md").write_text("# Changelog\n\n## 1.6.5\n\n- x\n\n## 1.6.4\n", encoding="utf-8")
    assert installed_agy_version(str(binary)) == (1, 6, 5)


@pytest.mark.parametrize(
    "package_json",
    ["", "not json", json.dumps([1, 2]), json.dumps({"name": "agy"}), json.dumps({"version": 164})],
)
def test_installed_version_is_none_for_malformed_metadata(tmp_path: Path, package_json: str) -> None:
    binary = install_fake_agy(tmp_path, version=None)
    (binary.parent.parent / "package.json").write_text(package_json, encoding="utf-8")
    assert installed_agy_version(str(binary)) is None


def test_installed_version_is_none_without_metadata(tmp_path: Path) -> None:
    assert installed_agy_version(str(install_fake_agy(tmp_path, version=None))) is None


def test_installed_version_is_none_for_unreadable_metadata(tmp_path: Path) -> None:
    binary = install_fake_agy(tmp_path, version=None)
    (binary.parent / "package.json").write_bytes(b"\xff\xfe\x00")
    assert installed_agy_version(str(binary)) is None


@pytest.mark.parametrize(
    "agent_args",
    [
        ["--model", "other"],
        ["--model=other"],
        ["-m", "other"],
        ["-m=other"],
        ["-p", "x", "--model"],
        ["--", "--model", "other"],
        ["--settings", "/tmp/s.json"],
        ["--settings=/tmp/s.json"],
        ["--settings-file", "/tmp/s.json"],
        ["--config", "/tmp/c.json"],
        ["--config-file=/tmp/c.json"],
        ["--server"],
        ["--shared-server"],
        ["--server-url=http://127.0.0.1:9000"],
        ["--use-server"],
    ],
)
def test_argument_conflicts_are_named(agent_args: list[str]) -> None:
    assert agy_argument_conflict(agent_args, "qwen-x") is not None


@pytest.mark.parametrize("agent_args", [["-p", "x", "--model"], ["-m"]])
def test_trailing_model_flag_without_value_has_its_own_reason(agent_args: list[str]) -> None:
    reason = agy_argument_conflict(agent_args, "qwen-x")
    assert reason is not None
    assert "no model value" in reason
    assert "None" not in reason


@pytest.mark.parametrize(
    "agent_args",
    [[], ["--model", "qwen-x"], ["--model=qwen-x"], ["-m", "qwen-x"], ["-p", "use --config"], ["--no-server"]],
)
def test_matching_model_and_unrelated_arguments_are_accepted(agent_args: list[str]) -> None:
    assert agy_argument_conflict(agent_args, "qwen-x") is None


def test_host_reachability_connects_once_and_closes() -> None:
    connection = Recorder.returning(None)
    connect = Recorder.returning(type("Connection", (), {"close": connection})())
    assert endpoint_reachable_from_host(LocalTarget("localhost", 8081), connect) is True
    assert connect.calls == [((("localhost", 8081),), {"timeout": 3.0})]
    assert len(connection.calls) == 1


def test_host_reachability_is_false_on_connection_error() -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionRefusedError("refused")

    assert endpoint_reachable_from_host(LocalTarget("localhost", 8081), refuse) is False


def test_host_reachability_is_false_without_port() -> None:
    connect = Recorder.returning(None)
    assert endpoint_reachable_from_host(LocalTarget("localhost"), connect) is False
    assert connect.calls == []


def test_planner_returns_route_when_everything_is_set_up(tmp_path: Path, host_reaches_endpoint: Recorder) -> None:
    planned = plan_agy_gateway_route(
        binary_path=str(install_fake_agy(tmp_path)),
        agent_args=["-p", "x"],
        model="qwen-x",
        port=8080,
        route=local_route(),
    )
    assert planned == AgyGatewayRoute(port=8080, model="qwen-x")
    assert host_reaches_endpoint.calls == [((LocalTarget("localhost", 8081),), {})]


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"model": None}, "no local model id is declared"),
        ({"model": ""}, "no local model id is declared"),
        ({"agent_args": ["--model", "other"]}, "name the model 'other'"),
        ({"agent_args": ["--settings=/tmp/s.json"]}, "name a settings file"),
        ({"agent_args": ["--shared-server"]}, "select a shared server"),
        ({"route": None}, "is not usable"),
        ({"route": "portless"}, "names no port"),
        ({"port": 8081}, "is the proxy port"),
        ({"reachable": False}, "is not reachable"),
        ({"version": "1.6.3"}, "agy 1.6.3 is older than 1.6.4"),
        ({"version": None}, "no readable version"),
    ],
)
def test_planner_refuses_with_named_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any], reason: str
) -> None:
    monkeypatch.setattr(
        f"{GATEWAY_MODULE}.endpoint_reachable_from_host", Recorder.returning(overrides.pop("reachable", True))
    )
    binary = install_fake_agy(tmp_path, overrides.pop("version", "1.6.4"))
    route = overrides.pop("route", local_route())
    options: dict[str, Any] = {
        "binary_path": str(binary),
        "agent_args": [],
        "model": "qwen-x",
        "port": 8080,
        "route": local_route("localhost") if route == "portless" else route,
        **overrides,
    }
    refusal = plan_agy_gateway_route(**options)
    assert isinstance(refusal, str)
    assert reason in refusal
    assert "Nothing was started and nothing was sent." in refusal
