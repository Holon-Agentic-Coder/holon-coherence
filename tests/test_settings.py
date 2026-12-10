from __future__ import annotations

import os
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from holon_coherence.commands import endpoints as endpoints_mod
from holon_coherence.commands.runner import build_proxy_env
from holon_coherence.commands.web_token import resolve_web_password
from holon_coherence.container import docker_run_args as docker_run_args_mod
from holon_coherence.container import lifecycle as lifecycle_mod
from holon_coherence.experimental.ringer_orchestrator import get_default_architect_model, get_default_executor_model
from holon_coherence.settings import (
    DEFAULT_AGENT_ID,
    DEFAULT_AGENT_ROLE,
    DEFAULT_ARCHITECT_MODEL,
    DEFAULT_CONTAINER_NAME,
    DEFAULT_EXECUTOR_MODEL,
    DEFAULT_PROXY_PORT,
    DEFAULT_WIRE_LOG_MAX_PENDING,
    CoherenceSettings,
    in_container,
    parse_bool,
    parse_non_negative_int,
    parse_optional_path,
    parse_optional_port,
    parse_optional_str,
    parse_path,
    parse_port,
    parse_str,
)


def test_from_env_defaults() -> None:
    settings = CoherenceSettings.from_env({})
    assert settings.web_password is None
    assert settings.api_token is None
    assert settings.web_inspector is False
    assert settings.proxy_port == DEFAULT_PROXY_PORT == 8080
    assert settings.proxy_port_override is None
    assert settings.container_name == DEFAULT_CONTAINER_NAME == "holon-coherence-proxy"
    assert settings.in_container is False
    assert settings.token_reduction is True
    assert settings.passive_monitoring is False
    assert settings.enable_wire_logging is True
    assert settings.ca_cert is None
    assert isinstance(settings.cache_dir, Path)
    assert isinstance(settings.wire_log_dir, Path)
    assert settings.wire_log_dir_override is None
    assert settings.wire_log_max_pending == DEFAULT_WIRE_LOG_MAX_PENDING == 256
    assert settings.wire_log_base_dir is None
    assert settings.agent_id == DEFAULT_AGENT_ID == "agy"
    assert settings.agent_role == DEFAULT_AGENT_ROLE == "executor"
    assert settings.agy_model is None
    assert settings.local_model is None
    assert settings.local_llm_base is None
    assert settings.architect_model == DEFAULT_ARCHITECT_MODEL == "claude-3-5-sonnet"
    assert settings.executor_model == DEFAULT_EXECUTOR_MODEL == "gemini-3.5-flash"
    assert settings.no_proxy is None
    assert settings.no_proxy_lower is None
    assert settings.proxy_port_raw is None
    assert settings.ssl_cert_file is None
    assert settings.requests_ca_bundle is None
    assert settings.curl_ca_bundle is None


def test_from_env_equals_default_instance() -> None:
    assert CoherenceSettings.from_env({}) == CoherenceSettings()


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", " Yes ", "on"])
def test_parse_bool_truthy(raw: str) -> None:
    assert parse_bool(raw, False) is True
    assert parse_bool(raw, True) is True


@pytest.mark.parametrize("raw", ["0", "false", "FALSE", " No ", "off"])
def test_parse_bool_falsy(raw: str) -> None:
    assert parse_bool(raw, True) is False
    assert parse_bool(raw, False) is False


@pytest.mark.parametrize("raw", [None, "", "   ", "maybe"])
@pytest.mark.parametrize("default", [True, False])
def test_parse_bool_invalid_or_empty_falls_back(raw: str | None, default: bool) -> None:
    assert parse_bool(raw, default) is default


@pytest.mark.parametrize(("raw", "expected"), [("1", 1), ("8080", 8080), (" 65535 ", 65535)])
def test_parse_port_valid(raw: str, expected: int) -> None:
    assert parse_port(raw, 8080) == expected


@pytest.mark.parametrize("raw", [None, "0", "-1", "65536", "abc", "", "   "])
def test_parse_port_invalid_or_out_of_range_falls_back(raw: str | None) -> None:
    assert parse_port(raw, 8080) == 8080


@pytest.mark.parametrize(("raw", "expected"), [("1", 1), ("8080", 8080), (" 65535 ", 65535)])
def test_parse_optional_port_valid(raw: str, expected: int) -> None:
    assert parse_optional_port(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "0", "-1", "65536", "abc"])
def test_parse_optional_port_invalid_returns_none(raw: str | None) -> None:
    assert parse_optional_port(raw) is None


@pytest.mark.parametrize(("raw", "expected"), [("0", 0), ("512", 512), (" 128 ", 128)])
def test_parse_non_negative_int_valid(raw: str, expected: int) -> None:
    assert parse_non_negative_int(raw, 256) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "-1", "abc"])
def test_parse_non_negative_int_invalid_falls_back(raw: str | None) -> None:
    assert parse_non_negative_int(raw, 256) == 256


def test_from_env_parses_proxy_and_wire_log_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = CoherenceSettings.from_env(
        {
            "HOLON_PROXY_PORT": "9095",
            "WIRE_LOG_DIR": "  ~/custom-wire  ",
            "WIRE_LOG_MAX_PENDING": "0",
            "HOLON_WIRE_LOG_BASE_DIR": "  ~/wire-base  ",
            "HOLON_AGENT_ID": "  custom-agent  ",
            "HOLON_ROLE": "  architect  ",
            "AGY_MODEL": "  gemini-2.5-pro  ",
            "HOLON_LOCAL_MODEL": "  qwen2.5-coder  ",
        }
    )
    assert settings.proxy_port == 9095
    assert settings.proxy_port_override == 9095
    assert settings.wire_log_dir == tmp_path / "custom-wire"
    assert settings.wire_log_dir_override == "~/custom-wire"
    assert settings.wire_log_max_pending == 0
    assert settings.wire_log_base_dir == tmp_path / "wire-base"
    assert settings.agent_id == "custom-agent"
    assert settings.agent_role == "architect"
    assert settings.agy_model == "gemini-2.5-pro"
    assert settings.local_model == "qwen2.5-coder"


def test_string_and_path_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    assert parse_optional_str("  secret-val  ") == "secret-val"
    assert parse_optional_str("   ") is None
    assert parse_optional_str("") is None
    assert parse_optional_str(None) is None
    assert parse_str("  custom-name  ", "fallback") == "custom-name"
    assert parse_str("   ", "fallback") == "fallback"
    assert parse_optional_path("   ") is None
    assert parse_path("   ", "~/.holon/cache") == tmp_path / ".holon" / "cache"

    settings = CoherenceSettings.from_env(
        {
            "HOLON_COHERENCE_WEB_PASSWORD": "  pw123  ",
            "HOLON_COHERENCE_API_TOKEN": "  tok456  ",
            "HOLON_CONTAINER_NAME": "  ",
            "HOLON_LOCAL_LLM_BASE": "  http://127.0.0.1:11434  ",
            "HOLON_CA_CERT": "  ~/certs/ca.pem  ",
            "CACHE_DIR": "~/custom-cache",
            "WIRE_LOG_DIR": "~/custom-logs",
        }
    )
    assert settings.web_password == "pw123"
    assert settings.api_token == "tok456"
    assert settings.container_name == DEFAULT_CONTAINER_NAME
    assert settings.local_llm_base == "http://127.0.0.1:11434"
    assert settings.ca_cert == tmp_path / "certs" / "ca.pem"
    assert settings.cache_dir == tmp_path / "custom-cache"
    assert settings.wire_log_dir == tmp_path / "custom-logs"


def test_settings_instance_is_frozen() -> None:
    settings = CoherenceSettings.from_env({})
    with pytest.raises(FrozenInstanceError):
        settings.proxy_port = 9999  # type: ignore[misc]


def test_from_env_reads_dynamically_without_import_freeze(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_PROXY_PORT", "9091")
    monkeypatch.setenv("HOLON_COHERENCE_WEB", "yes")
    first = CoherenceSettings.from_env()
    assert first.proxy_port == 9091
    assert first.web_inspector is True

    monkeypatch.setenv("HOLON_PROXY_PORT", "9092")
    monkeypatch.delenv("HOLON_COHERENCE_WEB")
    second = CoherenceSettings.from_env()
    assert second.proxy_port == 9092
    assert second.web_inspector is False


def test_resolve_web_password_uses_settings_dynamically(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_COHERENCE_WEB_PASSWORD", "  dynamic-pwd  ")
    assert resolve_web_password() == "dynamic-pwd"

    monkeypatch.setenv("HOLON_COHERENCE_WEB_PASSWORD", "   ")
    generated = resolve_web_password()
    assert generated and generated != "dynamic-pwd"


def test_build_proxy_env_normalizes_bools_and_merges_no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COHERENCE_TOKEN_REDUCTION", "false")
    monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "true")
    monkeypatch.setenv("NO_PROXY", "corp.internal,shared.local")
    monkeypatch.setenv("no_proxy", "dev.internal,shared.local")

    with monkeypatch.context() as m:
        m.setattr(os.path, "exists", lambda _path: True)
        m.setattr(
            "holon_coherence.commands.runner.get_or_create_merged_ca_bundle",
            lambda *_args, **_kwargs: "/tmp/merged.crt",
        )
        env = build_proxy_env("http://127.0.0.1:8080")

    assert env["COHERENCE_TOKEN_REDUCTION"] == "0"
    assert env["HOLON_PASSIVE_MONITORING"] == "1"
    entries = env["NO_PROXY"].split(",")
    assert "corp.internal" in entries
    assert "dev.internal" in entries
    assert entries.count("shared.local") == 1
    assert env["no_proxy"] == env["NO_PROXY"]


def test_ringer_orchestrator_models_read_dynamically(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_ARCHITECT_MODEL", "  custom-architect  ")
    monkeypatch.setenv("HOLON_EXECUTOR_MODEL", "  custom-executor  ")
    assert get_default_architect_model() == "custom-architect"
    assert get_default_executor_model() == "custom-executor"

    monkeypatch.delenv("HOLON_ARCHITECT_MODEL")
    monkeypatch.delenv("HOLON_EXECUTOR_MODEL")
    assert get_default_architect_model() == DEFAULT_ARCHITECT_MODEL
    assert get_default_executor_model() == DEFAULT_EXECUTOR_MODEL


SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
MIGRATED_MODULES = (
    "commands/ca.py",
    "commands/metrics.py",
    "commands/docker_ops.py",
    "commands/endpoints.py",
    "commands/start.py",
    "commands/local_llm_route.py",
    "commands/agents.py",
    "host_local.py",
    "container/lifecycle.py",
    "container/docker_probe.py",
    "container/docker_run_args.py",
)


def test_from_env_parses_ca_bundle_fields() -> None:
    settings = CoherenceSettings.from_env(
        {"SSL_CERT_FILE": "  /etc/ssl/a.pem  ", "REQUESTS_CA_BUNDLE": "", "CURL_CA_BUNDLE": "~/c.pem"}
    )
    assert (settings.ssl_cert_file, settings.requests_ca_bundle, settings.curl_ca_bundle) == (
        "/etc/ssl/a.pem",
        None,
        "~/c.pem",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, (None, None, 8080)),
        ("", (None, None, 8080)),
        ("   ", (None, None, 8080)),
        (" abc ", ("abc", None, 8080)),
        ("70000", ("70000", None, 8080)),
        (" 9191 ", ("9191", 9191, 9191)),
    ],
)
def test_from_env_proxy_port_raw_distinguishes_unset_from_invalid(
    raw: str | None, expected: tuple[str | None, int | None, int]
) -> None:
    environ = {} if raw is None else {"HOLON_PROXY_PORT": raw}
    settings = CoherenceSettings.from_env(environ)
    assert (settings.proxy_port_raw, settings.proxy_port_override, settings.proxy_port) == expected


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, None),
        ({"HOLON_HOST_LOCAL_HOSTS": "   "}, None),
        ({"HOLON_HOST_LOCAL_HOSTS": "  localhost:11434,127.0.0.1:8081  "}, "localhost:11434,127.0.0.1:8081"),
    ],
)
def test_from_env_parses_host_local_hosts(environ: dict[str, str], expected: str | None) -> None:
    assert CoherenceSettings.from_env(environ).host_local_hosts == expected
    assert CoherenceSettings().host_local_hosts is None


@pytest.mark.parametrize(
    ("marker_exists", "environ", "expected"),
    [
        (False, {}, False),
        (False, {"HOLON_IN_CONTAINER": "1"}, True),
        (False, {"HOLON_IN_CONTAINER": "0"}, False),
        (False, {"HOLON_IN_CONTAINER": "maybe"}, False),
        (False, {"HOLON_IN_CONTAINER": " TRUE "}, True),
        (True, {}, True),
        (True, {"HOLON_IN_CONTAINER": "0"}, True),
    ],
)
def test_in_container_combines_marker_and_env_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, marker_exists: bool, environ: dict[str, str], expected: bool
) -> None:
    marker = tmp_path / ".dockerenv"
    if marker_exists:
        marker.touch()
    monkeypatch.setattr("holon_coherence.settings.DOCKERENV_PATH", str(marker))
    assert in_container(environ) is expected


def test_in_container_reads_process_env_at_call_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holon_coherence.settings.DOCKERENV_PATH", str(tmp_path / ".dockerenv"))
    monkeypatch.setenv("HOLON_IN_CONTAINER", "1")
    assert in_container() is True
    monkeypatch.delenv("HOLON_IN_CONTAINER")
    assert in_container() is False


def test_default_constants_come_from_settings() -> None:
    assert lifecycle_mod.DEFAULT_CONTAINER_NAME is DEFAULT_CONTAINER_NAME
    assert endpoints_mod.DEFAULT_CONTAINER_NAME is DEFAULT_CONTAINER_NAME
    assert lifecycle_mod.DEFAULT_PROXY_PORT is DEFAULT_PROXY_PORT
    assert docker_run_args_mod.DEFAULT_PROXY_PORT is DEFAULT_PROXY_PORT
    assert DEFAULT_CONTAINER_NAME == "holon-coherence-proxy"
    assert DEFAULT_PROXY_PORT == 8080


@pytest.mark.parametrize("rel_path", MIGRATED_MODULES)
def test_migrated_modules_have_no_direct_env_reads(rel_path: str) -> None:
    source = (SRC_ROOT / rel_path).read_text(encoding="utf-8")
    assert "os.getenv" not in source
    assert "os.environ.get" not in source
