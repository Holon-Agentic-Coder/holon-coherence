from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.host_local import LocalTarget, encode_declared_servers, expand_equivalence_class
from holon_coherence.hybrid_cache import HybridCacheStore
from holon_coherence.local_server_cache_scope import LOCAL_SERVER_NAMESPACE_MARK, cache_namespace, server_scope_of
from holon_coherence.local_server_groups import parse_server_name, server_name_prefix
from holon_coherence.proxy.addon import MitmproxyAddon

PROXY_PORT = 8080
CHAT_PATH = "/v1/chat/completions"
SERVER_A = LocalTarget("localhost", 11434)
SERVER_B = LocalTarget("127.0.0.1", 8081)
LONG_PROMPT = " ".join(f"word{i}" for i in range(60))
BODY = {"model": "m", "messages": [{"role": "user", "content": f"{LONG_PROMPT} project secret"}]}
NEAR_BODY = {"model": "m", "messages": [{"role": "user", "content": f"{LONG_PROMPT} project secrets"}]}
ANSWER = {"id": "a", "choices": [{"message": {"role": "assistant", "content": "answer"}}]}


class _Request:
    def __init__(self, host: str, port: int, path: str, body: dict[str, Any]) -> None:
        self.host = host
        self.port = port
        self.scheme = "http"
        self.path = path
        self.method = "POST"
        self.headers: dict[str, str] = {"Content-Type": "application/json"}
        self.text = json.dumps(body)

    @property
    def pretty_host(self) -> str:
        return self.host

    @property
    def pretty_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}{self.path}"

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


class _Response:
    def __init__(self, body: dict[str, Any]) -> None:
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}
        self.stream: Any = None
        self.text = json.dumps(body)

    def get_text(self) -> str:
        return self.text


class _Flow:
    def __init__(self, request: _Request) -> None:
        self.id = "flow"
        self.request = request
        self.response: Any = None


@pytest.fixture
def addon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MitmproxyAddon:
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("HOLON_PASSIVE_MONITORING", "HOLON_PROXY_PORT", "HOLON_WIRE_LOG_BASE_DIR", "ENABLE_WIRE_LOGGING"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(
        importlib.import_module("holon_coherence.proxy.steps.route_local_target"), "in_container", lambda: False
    )
    for mod in (
        "holon_coherence.proxy.addon",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.steps.apply_cache",
        "holon_coherence.proxy.steps.record_metrics",
    ):
        monkeypatch.setattr(importlib.import_module(mod), "log_telemetry", lambda _msg: None)
    proxy = MitmproxyAddon(cache_dir=str(tmp_path / "cache"), wire_log_dir=str(tmp_path / "wire"))
    monkeypatch.setattr(proxy, "_proxy_own_ports", lambda: (PROXY_PORT,))
    return proxy


def _recorded_scope(flow: _Flow) -> object:
    return vars(flow)["holon_server_scope"]


def _declare(monkeypatch: pytest.MonkeyPatch, *targets: LocalTarget) -> None:
    groups = tuple((target, *(s for s in expand_equivalence_class(target) if s != target)) for target in targets)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers(groups))


def _session_path(target: LocalTarget | None) -> str:
    return f"{server_name_prefix(target)}{CHAT_PATH}" if target else CHAT_PATH


def _send(
    addon: MitmproxyAddon, path: str, body: dict[str, Any], host: str = "127.0.0.1", port: int = PROXY_PORT
) -> _Flow:
    flow = _Flow(_Request(host, port, path, body))
    addon.request(flow)
    if flow.response is None:
        flow.response = _Response(ANSWER)
        addon.responseheaders(flow)
    addon.response(flow)
    return flow


def _served_from_cache(flow: _Flow) -> bool:
    return getattr(flow, "is_cached", False) is True


@pytest.mark.parametrize(("first", "second"), [(SERVER_A, SERVER_B), (SERVER_B, SERVER_A)])
@pytest.mark.parametrize("second_body", [BODY, NEAR_BODY], ids=["same-body", "near-identical-body"])
def test_two_servers_never_share_an_answer(
    addon: MitmproxyAddon,
    monkeypatch: pytest.MonkeyPatch,
    first: LocalTarget,
    second: LocalTarget,
    second_body: dict[str, Any],
) -> None:
    _declare(monkeypatch, SERVER_A, SERVER_B)
    assert not _served_from_cache(_send(addon, _session_path(first), BODY))
    assert _served_from_cache(_send(addon, _session_path(first), second_body))
    assert not _served_from_cache(_send(addon, _session_path(second), second_body))


@pytest.mark.parametrize(("first", "second"), [(SERVER_A, SERVER_B), (SERVER_B, SERVER_A)])
def test_streaming_requests_are_neither_stored_nor_served(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch, first: LocalTarget, second: LocalTarget
) -> None:
    _declare(monkeypatch, SERVER_A, SERVER_B)
    streaming = {**BODY, "stream": True}
    assert not _served_from_cache(_send(addon, _session_path(first), streaming))
    assert not _served_from_cache(_send(addon, _session_path(second), streaming))
    assert not _served_from_cache(_send(addon, _session_path(first), streaming))
    assert not _served_from_cache(_send(addon, _session_path(second), BODY))


def test_unnamed_request_shares_the_scope_of_the_single_declared_server(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, SERVER_A)
    named = _send(addon, _session_path(SERVER_A), BODY)
    unnamed = _send(addon, _session_path(None), BODY)
    assert _recorded_scope(named) == _recorded_scope(unnamed) == server_scope_of((SERVER_A,))
    assert _served_from_cache(unnamed)


def test_other_spelling_of_the_same_server_shares_its_scope(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, SERVER_A, SERVER_B)
    _send(addon, _session_path(SERVER_A), BODY)
    other_spelling = _send(addon, _session_path(LocalTarget("127.0.0.1", 11434)), BODY)
    assert _served_from_cache(other_spelling)


def test_intercepted_request_to_a_declared_server_is_scoped_to_it(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare(monkeypatch, SERVER_A, SERVER_B)
    _send(addon, CHAT_PATH, BODY, host="localhost", port=11434)
    intercepted_b = _send(addon, CHAT_PATH, BODY, host="127.0.0.1", port=8081)
    assert _recorded_scope(intercepted_b) == server_scope_of((SERVER_B,))
    assert not _served_from_cache(intercepted_b)
    assert _served_from_cache(_send(addon, _session_path(SERVER_A), BODY))


def test_request_without_a_local_server_keeps_the_bare_provider_namespace(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
    cleaned = addon.interceptor.cleaner.process_payload_with_stats(BODY, provider="openai").payload
    HybridCacheStore(cache_dir=addon.interceptor.cache_dir).put(cleaned, ANSWER, provider="openai")
    flow = _send(addon, CHAT_PATH, BODY, host="api.openai.com", port=443)
    assert _recorded_scope(flow) == ""
    assert _served_from_cache(flow)


def test_cloud_entry_is_not_served_to_a_local_server(addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
    _send(addon, CHAT_PATH, BODY, host="api.openai.com", port=443)
    _declare(monkeypatch, SERVER_A)
    assert not _served_from_cache(_send(addon, _session_path(SERVER_A), BODY))


def test_scoped_namespace_cannot_be_spelled_by_a_server_name() -> None:
    assert cache_namespace("openai", "") == "openai"
    assert cache_namespace("openai", "localhost:11434") == f"openai{LOCAL_SERVER_NAMESPACE_MARK}localhost:11434"
    assert parse_server_name(f"anthropic{LOCAL_SERVER_NAMESPACE_MARK}x:1") is None


def test_localhost_and_own_hostname_share_cache_scope_while_remote_hostname_stays_isolated(
    addon: MitmproxyAddon, monkeypatch: pytest.MonkeyPatch
) -> None:
    own_host = (LocalTarget("devbox", 11434), LocalTarget("host.docker.internal", 11434))
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers(((SERVER_A,), own_host)))
    named_localhost = _send(addon, _session_path(SERVER_A), BODY)
    named_own = _send(addon, _session_path(LocalTarget("devbox", 11434)), BODY)
    unnamed = _send(addon, _session_path(None), BODY)
    assert _recorded_scope(named_localhost) == _recorded_scope(named_own) == _recorded_scope(unnamed)
    assert _served_from_cache(named_own)
    assert _served_from_cache(unnamed)

    remote = LocalTarget("lanbox", 11434)
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", encode_declared_servers(((SERVER_A,), own_host, (remote,))))
    remote_flow = _send(addon, _session_path(remote), BODY)
    assert _recorded_scope(remote_flow) != _recorded_scope(named_localhost)
    assert not _served_from_cache(remote_flow)
