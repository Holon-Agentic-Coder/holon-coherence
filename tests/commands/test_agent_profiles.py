from __future__ import annotations

import argparse
import ast
import dataclasses
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest

from holon_coherence.commands import agent_profiles
from holon_coherence.commands.address_display import UNREADABLE_ADDRESS, displayable_address
from holon_coherence.commands.agent_help import _print_agent_help, _print_run_agent_help
from holon_coherence.commands.agent_profiles import (
    AGENT_PROFILES,
    SUPPORTED_AGENTS,
    AgentProfile,
    _apply_openai_compatible_env,
    agent_profile,
    loopback_gateway_diagnostic,
)
from holon_coherence.commands.agents import AGENT_BINARY_MAP, build_agent_env, register, resolve_agent_binary
from holon_coherence.commands.gateway_bypass_warning import agy_gateway_bypass_warning
from holon_coherence.commands.unverified_route import (
    UNVERIFIED_LOCAL_ROUTE_PROFILES,
    UNVERIFIED_LOCAL_ROUTE_PROGRAMS,
    shell_command_programs,
    unverified_local_route_refusal,
    unverified_workload_program,
)

_COMMANDS_DIR = Path(agent_profiles.__file__).parent
_SHARED_OPTION_DESTS = ("ephemeral", "port", "model", "local_llm_base", "local_llm_endpoint", "agent_args")


@pytest.fixture
def clean_agent_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for var in ("HOLON_AGENT_KEY", "HOLON_LOCAL_LLM_BASE", "ANTHROPIC_API_KEY", "USER", "AGY_GATEWAY_URL"):
        monkeypatch.delenv(var, raising=False)
    for profile in AGENT_PROFILES.values():
        for var in profile.auth_key_env_vars:
            monkeypatch.delenv(var, raising=False)
    return monkeypatch


@pytest.fixture
def quiet_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("holon_coherence.commands.agents.build_proxy_env", lambda *args, **kwargs: {})


def test_registry_lists_each_supported_agent_sorted() -> None:
    assert SUPPORTED_AGENTS == tuple(sorted(AGENT_PROFILES)) == ("agy", "claude", "codex", "opencode", "pi")
    assert all(profile.name == name for name, profile in AGENT_PROFILES.items())
    assert {name: list(profile.binaries) for name, profile in AGENT_PROFILES.items()} == AGENT_BINARY_MAP
    assert AGENT_PROFILES["agy"].binaries == ("agy", "antigravity")
    assert AGENT_PROFILES["codex"].binaries == ("codex", "chatgpt")


def test_registry_is_read_only() -> None:
    with pytest.raises(TypeError):
        cast(Any, AGENT_PROFILES)["newagent"] = AgentProfile(name="newagent", binaries=("newagent",))
    with pytest.raises(dataclasses.FrozenInstanceError):
        cast(Any, AGENT_PROFILES["pi"]).binaries = ("other",)


def test_only_claude_keeps_existing_auth_key(clean_agent_env: pytest.MonkeyPatch) -> None:
    assert [name for name, profile in AGENT_PROFILES.items() if profile.auth_key_keeps_existing] == ["claude"]
    clean_agent_env.setenv("HOLON_AGENT_KEY", "hk")
    clean_agent_env.setenv("ANTHROPIC_API_KEY", "pre")
    assert build_agent_env("claude", 8080)["ANTHROPIC_API_KEY"] == "pre"
    assert build_agent_env("claude", 8080, local_llm_base="localhost:8081")["ANTHROPIC_API_KEY"] == "hk"


def test_openai_compatible_agents_share_one_applier(clean_agent_env: pytest.MonkeyPatch) -> None:
    appliers = {AGENT_PROFILES[name].apply_local_llm_env for name in ("codex", "opencode", "pi")}
    assert appliers == {_apply_openai_compatible_env}
    for name in ("codex", "opencode", "pi"):
        env = build_agent_env(name, 8080, model="m1", local_llm_base="localhost:8081")
        assert env["OPENAI_BASE_URL"] == "http://127.0.0.1:8080/v1"
        assert env["OPENAI_MODEL"] == "m1"
        assert "OPENAI_MODEL" not in build_agent_env(name, 8080, local_llm_base="localhost:8081")


@pytest.mark.parametrize(
    ("server_path", "anthropic", "openai", "gemini"),
    [
        ("", "http://127.0.0.1:8080", "http://127.0.0.1:8080/v1", "http://127.0.0.1.nip.io:8080"),
        (
            "/holon-local/localhost:8081",
            "http://127.0.0.1:8080/holon-local/localhost:8081",
            "http://127.0.0.1:8080/holon-local/localhost:8081/v1",
            "http://127.0.0.1.nip.io:8080/holon-local/localhost:8081",
        ),
    ],
    ids=["unnamed", "named"],
)
def test_appliers_put_the_server_path_into_every_base_address(
    clean_agent_env: pytest.MonkeyPatch, server_path: str, anthropic: str, openai: str, gemini: str
) -> None:
    env: dict[str, str] = {}
    for name in AGENT_PROFILES:
        AGENT_PROFILES[name].apply_local_llm_env(env, 8080, server_path, None, None)
    assert (env["ANTHROPIC_BASE_URL"], env["OPENAI_BASE_URL"], env["AGY_GATEWAY_URL"]) == (anthropic, openai, gemini)


def test_agy_gets_gateway_and_placeholder_keys(clean_agent_env: pytest.MonkeyPatch) -> None:
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
    assert env["GEMINI_API_KEY"] == env["AGY_USER_TOKEN"] == "dummy-local-key"


@pytest.mark.parametrize(
    "gateway_url",
    [
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://127.0.0.53:80",
        "http://[::1]:8080",
        "http://agy.localhost:8080",
        "localhost:8080",
    ],
)
def test_loopback_gateway_diagnostic_flags_each_loopback_spelling(gateway_url: str) -> None:
    message = loopback_gateway_diagnostic(gateway_url)
    assert message is not None
    assert displayable_address(gateway_url) in message
    assert "proxy" in message
    assert "127.0.0.1.nip.io" in message


@pytest.mark.parametrize(
    "gateway_url",
    [
        "http://127.0.0.1.nip.io:8080",
        "http://host.docker.internal:8080",
        "http://192.168.2.13:8080",
        "https://example.com",
        "",
        "http://",
        "http://[::1",
        "http://ag[y:8080",
    ],
)
def test_loopback_gateway_diagnostic_accepts_non_loopback_spellings(gateway_url: str) -> None:
    assert loopback_gateway_diagnostic(gateway_url) is None


@pytest.mark.parametrize(
    "gateway_url",
    [
        "http://localhost:11434",
        "http://LOCALHOST.:11434",
        "http://127.0.0.1:11434",
        "http://127.1.2.3:9000",
        "http://[::1]:11434",
        "http://model.localhost:11434",
        "localhost:11434",
        "http://localhost",
    ],
)
def test_agy_gateway_bypass_warning_names_each_loopback_spelling(gateway_url: str) -> None:
    message = agy_gateway_bypass_warning("agy", {"AGY_LLM_GATEWAY_URL": gateway_url}, 8080, None)
    assert message is not None
    assert displayable_address(gateway_url) in message
    for fragment in ("bypass", "port 8080", "Unset AGY_LLM_GATEWAY_URL", "--local-llm-base", "--model"):
        assert fragment in message


@pytest.mark.parametrize(
    "gateway_url",
    [
        "http://127.0.0.1:8080",
        "http://localhost:8080",
        "http://LOCALHOST.:8080",
        "127.0.0.1:8080",
        "http://192.168.2.13:11434",
        "https://gateway.example.com",
        "http://127.0.0.1.nip.io:11434",
        "",
        "   ",
        "http://localhost:notaport",
        "http://[::1",
    ],
)
def test_agy_gateway_bypass_warning_is_silent_for_proxy_or_non_loopback_gateway(gateway_url: str) -> None:
    assert agy_gateway_bypass_warning("agy", {"AGY_LLM_GATEWAY_URL": gateway_url}, 8080, None) is None


@pytest.mark.parametrize(
    "gateway_url",
    [
        "http://[::1]:8080",
        "http://127.0.0.2:8080",
        "http://127.255.255.254:8080",
        "http://model.localhost:8080",
        "http://127.0.0.1:11434",
        "http://[::1]:11434",
    ],
)
def test_agy_gateway_bypass_warning_treats_only_proxy_host_and_port_as_the_proxy(gateway_url: str) -> None:
    assert agy_gateway_bypass_warning("agy", {"AGY_LLM_GATEWAY_URL": gateway_url}, 8080, None) is not None


_SECRET_GATEWAY_URLS = (
    "http://user:secret@localhost:11434/v1?token=tok3n#frag",
    "http://localhost:11434/?token=tok3n",
    "http://localhost:11434#frag",
)
_SECRET_FRAGMENTS = ("user", "secret", "tok3n", "frag", "/v1")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://user:secret@localhost:11434/v1?token=tok3n#frag", "http://localhost:11434"),
        ("https://gw.example.com/?api_key=tok3n", "https://gw.example.com"),
        ("http://[::1]:9000#frag", "http://[::1]:9000"),
        ("localhost:11434", "http://localhost:11434"),
    ],
)
def test_displayable_address_keeps_only_scheme_host_and_port(value: str, expected: str) -> None:
    rendered = displayable_address(value)
    assert rendered == expected
    for fragment in _SECRET_FRAGMENTS:
        assert fragment not in rendered


@pytest.mark.parametrize("value", ["not a url secret", "http://localhost:abc", "http://[::1", "://"])
def test_displayable_address_never_repeats_an_unreadable_value(value: str) -> None:
    rendered = displayable_address(value)
    assert rendered == UNREADABLE_ADDRESS
    assert value not in rendered


@pytest.mark.parametrize("gateway_url", _SECRET_GATEWAY_URLS)
def test_gateway_diagnostics_never_print_userinfo_query_or_fragment(gateway_url: str) -> None:
    messages = (
        loopback_gateway_diagnostic(gateway_url),
        agy_gateway_bypass_warning("agy", {"AGY_LLM_GATEWAY_URL": gateway_url}, 8080, None),
    )
    for message in messages:
        assert message is not None
        assert "http://localhost:11434" in message
        for fragment in _SECRET_FRAGMENTS:
            assert fragment not in message


@pytest.mark.parametrize("gateway_url", _SECRET_GATEWAY_URLS)
def test_agy_env_applier_never_prints_gateway_secrets(
    gateway_url: str,
    clean_agent_env: pytest.MonkeyPatch,
    quiet_proxy_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clean_agent_env.setenv("AGY_GATEWAY_URL", gateway_url)
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
    stderr = capsys.readouterr().err
    assert "http://localhost:11434" in stderr
    for fragment in _SECRET_FRAGMENTS:
        assert fragment not in stderr


def test_agy_env_applier_is_silent_for_unreadable_gateway_and_still_overwrites_it(
    clean_agent_env: pytest.MonkeyPatch, quiet_proxy_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_agent_env.setenv("AGY_GATEWAY_URL", "not a url secret")
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("command", "programs"),
    [
        ("agy -p hi", ("agy",)),
        ("FOO=1 antigravity -p hi", ("antigravity",)),
        ("cd /tmp && agy -p hi", ("cd", "agy")),
        ("echo x | /usr/local/bin/agy", ("echo", "/usr/local/bin/agy")),
        ("echo x;agy\nclaude", ("echo", "agy", "claude")),
        ("echo 'unterminated ; agy", ("echo", "agy")),
        ("echo agy", ("echo",)),
    ],
)
def test_shell_command_programs_takes_the_first_word_of_each_simple_command(
    command: str, programs: tuple[str, ...]
) -> None:
    assert shell_command_programs(command) == programs


@pytest.mark.parametrize(
    ("command", "program"),
    [("echo x | /usr/local/bin/agy", "agy"), ("FOO=1 antigravity", "antigravity"), ("echo agy", None)],
)
def test_unverified_workload_program_names_the_agy_program(command: str, program: str | None) -> None:
    assert unverified_workload_program(command) == program


def test_unverified_local_route_refusal_names_the_launcher() -> None:
    default = unverified_local_route_refusal("agy", "localhost:8081")
    assert default is not None
    assert "through 'holon-coherence run':" in default
    assert default == unverified_local_route_refusal("agy", "localhost:8081", launcher="run")
    ab_test = unverified_local_route_refusal("agy", "localhost:8081", launcher="ab-test")
    assert ab_test == default.replace("holon-coherence run'", "holon-coherence ab-test'")


def test_agy_gateway_bypass_warning_is_silent_when_unset() -> None:
    assert agy_gateway_bypass_warning("agy", {}, 8080, None) is None


@pytest.mark.parametrize("program", ["claude", "codex", "pi", "opencode", "/usr/bin/claude"])
def test_agy_gateway_bypass_warning_is_silent_for_other_harnesses(program: str) -> None:
    assert agy_gateway_bypass_warning(program, {"AGY_LLM_GATEWAY_URL": "http://localhost:11434"}, 8080, None) is None


def test_agy_gateway_bypass_warning_is_silent_with_declared_endpoint() -> None:
    env = {"AGY_LLM_GATEWAY_URL": "http://localhost:11434"}
    assert agy_gateway_bypass_warning("agy", env, 8080, "localhost:8081") is None


@pytest.mark.parametrize("program", ["antigravity", "/usr/local/bin/agy", "/opt/bin/antigravity"])
def test_agy_gateway_bypass_warning_matches_agy_binary_names_and_paths(program: str) -> None:
    env = {"AGY_LLM_GATEWAY_URL": "http://localhost:11434"}
    assert agy_gateway_bypass_warning(program, env, 8080, None) is not None


def test_agy_env_applier_warns_when_environment_names_loopback_gateway(
    clean_agent_env: pytest.MonkeyPatch, quiet_proxy_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_agent_env.setenv("AGY_GATEWAY_URL", "http://localhost:9999")
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
    stderr = capsys.readouterr().err
    assert "http://localhost:9999" in stderr
    assert "proxy" in stderr
    assert "127.0.0.1.nip.io" in stderr


@pytest.mark.parametrize("preexisting", [None, "http://127.0.0.1.nip.io:7777"])
def test_agy_env_applier_is_silent_for_unset_or_non_loopback_gateway(
    preexisting: str | None,
    clean_agent_env: pytest.MonkeyPatch,
    quiet_proxy_env: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if preexisting is not None:
        clean_agent_env.setenv("AGY_GATEWAY_URL", preexisting)
    env = build_agent_env("agy", 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://127.0.0.1.nip.io:8080"
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("agent_name", ["claude", "codex"])
def test_other_agents_never_emit_gateway_diagnostic(
    agent_name: str, clean_agent_env: pytest.MonkeyPatch, quiet_proxy_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_agent_env.setenv("AGY_GATEWAY_URL", "http://localhost:9999")
    env = build_agent_env(agent_name, 8080, local_llm_base="localhost:8081")
    assert env["AGY_GATEWAY_URL"] == "http://localhost:9999"
    assert capsys.readouterr().err == ""


def test_unknown_agent_resolves_own_binary_and_gets_no_agent_env(clean_agent_env: pytest.MonkeyPatch) -> None:
    profile = agent_profile("zz")
    assert profile.binaries == ("zz",)
    env: dict[str, str] = {}
    profile.apply_local_llm_env(env, 8080, "/holon-local/localhost:8081", "m1", "hk")
    profile.apply_auth_key_env(env, "hk")
    assert env == {}
    clean_agent_env.setattr("holon_coherence.commands.agents.shutil.which", lambda name: f"/opt/{name}")
    assert resolve_agent_binary("zz") == "/opt/zz"
    clean_agent_env.setenv("HOLON_AGENT_KEY", "hk")
    proxy_only = build_agent_env("zz", 8080)
    local = build_agent_env("zz", 8080, model="m1", local_llm_base="localhost:8081")
    assert local == {**proxy_only, "USER": "holon"}


def test_added_profile_needs_no_other_edit(clean_agent_env: pytest.MonkeyPatch) -> None:
    added = AgentProfile(
        name="newagent",
        binaries=("newagent-cli",),
        apply_local_llm_env=_apply_openai_compatible_env,
        auth_key_env_vars=("NEWAGENT_API_KEY",),
    )
    clean_agent_env.setattr(agent_profiles, "AGENT_PROFILES", MappingProxyType({**AGENT_PROFILES, "newagent": added}))
    clean_agent_env.setattr("holon_coherence.commands.agents.shutil.which", {"newagent-cli": "/opt/newagent-cli"}.get)
    assert resolve_agent_binary("newagent") == "/opt/newagent-cli"
    clean_agent_env.setenv("HOLON_AGENT_KEY", "hk")
    env = build_agent_env("newagent", 8080, model="m", local_llm_base="localhost:8081")
    assert env["OPENAI_BASE_URL"] == "http://127.0.0.1:8080/v1"
    assert env["OPENAI_MODEL"] == "m"
    assert env["NEWAGENT_API_KEY"] == "hk"


@pytest.mark.parametrize("module_name", ["agents.py", "agent_help.py", "agent_flags.py"])
def test_runner_modules_hold_no_agent_name_literal(module_name: str) -> None:
    tree = ast.parse((_COMMANDS_DIR / module_name).read_text(encoding="utf-8"))
    literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    assert not literals & set(SUPPORTED_AGENTS)


@pytest.mark.parametrize("agent_name", SUPPORTED_AGENTS)
def test_help_screens_share_one_options_block(agent_name: str, capsys: pytest.CaptureFixture[str]) -> None:
    _print_agent_help(agent_name)
    agent_screen = capsys.readouterr().out
    _print_run_agent_help()
    run_agent_screen = capsys.readouterr().out
    marker = "  agent_args"
    assert agent_screen[agent_screen.index(marker) :] == run_agent_screen[run_agent_screen.index(marker) :]
    assert f"Target agent ({', '.join(SUPPORTED_AGENTS)})" in run_agent_screen


def test_register_builds_run_agent_and_one_parser_per_agent() -> None:
    root = argparse.ArgumentParser(prog="holon-coherence")
    parsers = register(root.add_subparsers(dest="command"))
    assert [parser.prog.split()[-1] for parser in parsers] == ["run-agent", *SUPPORTED_AGENTS]
    shared = [
        [
            (action.dest, tuple(action.option_strings))
            for action in parser._actions
            if action.dest in _SHARED_OPTION_DESTS
        ]
        for parser in parsers
    ]
    assert all(options == shared[0] for options in shared)
    assert [dest for dest, _ in shared[0]] == list(_SHARED_OPTION_DESTS)
    agent_action = next(action for action in parsers[0]._actions if action.dest == "agent")
    assert tuple(agent_action.choices or ()) == SUPPORTED_AGENTS


def test_only_agy_needs_proxy_translated_local_requests() -> None:
    translating = {name for name, profile in AGENT_PROFILES.items() if profile.proxy_translates_local_requests}
    assert translating == {"agy"}


@pytest.mark.parametrize("agent_name", SUPPORTED_AGENTS)
def test_declared_local_model_only_names_an_id_for_translating_agents(agent_name: str) -> None:
    profile = AGENT_PROFILES[agent_name]
    expected = "qwen-x" if profile.proxy_translates_local_requests else ""
    assert profile.declared_local_model("qwen-x") == expected
    assert profile.declared_local_model(None) == ""


def test_only_agy_needs_launch_arguments_for_its_local_route() -> None:
    assert [name for name, profile in AGENT_PROFILES.items() if not profile.verifies_local_route] == ["agy"]
    assert [profile.name for profile in UNVERIFIED_LOCAL_ROUTE_PROFILES] == ["agy"]
    assert {"agy", "antigravity"} == UNVERIFIED_LOCAL_ROUTE_PROGRAMS


@pytest.mark.parametrize(
    ("program", "program_name"),
    [
        ("agy", "agy"),
        ("/usr/local/bin/agy", "agy"),
        ("./antigravity", "antigravity"),
        ("/opt/bin/antigravity", "antigravity"),
    ],
)
def test_run_refuses_agy_programs_with_endpoint(program: str, program_name: str) -> None:
    refusal = unverified_local_route_refusal(program, "localhost:8081")
    assert refusal is not None
    assert f"cannot pass the launch arguments that keep '{program_name}' on the local model server" in refusal
    assert "'localhost:8081'" in refusal
    assert "Nothing was started and nothing was sent." in refusal
    assert "holon-coherence agy --local-llm-base localhost:8081 --model <id>" in refusal


@pytest.mark.parametrize(
    ("program", "local_llm_base"),
    [
        ("agy2", "localhost:8081"),
        ("pagy", "localhost:8081"),
        ("agy.sh", "localhost:8081"),
        ("curl", "localhost:8081"),
        ("claude", "localhost:8081"),
        ("agy", None),
        ("agy", ""),
    ],
)
def test_run_allows_other_programs_and_undeclared_endpoint(program: str, local_llm_base: str | None) -> None:
    assert unverified_local_route_refusal(program, local_llm_base) is None
