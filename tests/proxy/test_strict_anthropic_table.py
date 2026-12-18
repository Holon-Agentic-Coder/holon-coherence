from __future__ import annotations

import copy
import types
from typing import Any

import pytest

from holon_coherence.proxy.normalise.anthropic import normalize_anthropic_request

UNSUPPORTED_TOP_LEVEL_KEYS: tuple[str, ...] = ("thinking", "output_config", "context_management")


def _flow_stub(headers: dict[str, str] | None = None) -> types.SimpleNamespace:
    return types.SimpleNamespace(request=types.SimpleNamespace(headers=headers))


def _baseline_messages() -> list[dict[str, Any]]:
    return [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize("unsupported_key", UNSUPPORTED_TOP_LEVEL_KEYS)
def test_normalize_anthropic_request_pops_unsupported_top_level_key_and_keeps_siblings(unsupported_key: str) -> None:
    data = {
        "model": "m",
        "messages": _baseline_messages(),
        "max_tokens": 10,
        unsupported_key: {"nested": True},
    }
    result, is_local = normalize_anthropic_request(_flow_stub(), data, True)
    assert unsupported_key not in result
    assert is_local is True
    assert result["model"] == "m"
    assert result["messages"] == _baseline_messages()
    assert result["max_tokens"] == 10


def test_normalize_anthropic_request_strips_cache_control_from_system_block_list() -> None:
    data = {
        "system": [
            {"type": "text", "text": "a", "cache_control": {"type": "ephemeral"}},
            "plain",
        ],
        "messages": _baseline_messages(),
    }
    result, _ = normalize_anthropic_request(_flow_stub(), data, True)
    assert result["system"] == [{"type": "text", "text": "a"}, "plain"]


def test_normalize_anthropic_request_strips_cache_control_from_system_dict() -> None:
    data = {"system": {"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}}
    result, _ = normalize_anthropic_request(_flow_stub(), data, True)
    assert result["system"] == {"type": "text", "text": "s"}


def test_normalize_anthropic_request_strips_cache_control_from_message_level_key_and_content_parts() -> None:
    data = {
        "messages": [
            {
                "role": "user",
                "cache_control": {"type": "ephemeral"},
                "content": [{"type": "text", "text": "t", "cache_control": {"type": "ephemeral"}}],
            }
        ]
    }
    result, _ = normalize_anthropic_request(_flow_stub(), data, True)
    assert result["messages"] == [{"role": "user", "content": [{"type": "text", "text": "t"}]}]


def test_normalize_anthropic_request_strips_cache_control_from_tools() -> None:
    data = {"tools": [{"name": "t", "input_schema": {}, "cache_control": {"type": "ephemeral"}}]}
    result, _ = normalize_anthropic_request(_flow_stub(), data, True)
    assert result["tools"] == [{"name": "t", "input_schema": {}}]


@pytest.mark.parametrize("beta_header_name", ("anthropic-beta", "Anthropic-Beta"))
def test_normalize_anthropic_request_deletes_beta_headers_case_insensitively(beta_header_name: str) -> None:
    headers = {beta_header_name: "vertex-2023-10-16", "content-type": "application/json"}
    normalize_anthropic_request(_flow_stub(headers), {"messages": _baseline_messages()}, True)
    assert headers == {"content-type": "application/json"}


def test_normalize_anthropic_request_returns_clean_payload_unchanged() -> None:
    data = {"model": "m", "messages": _baseline_messages()}
    pristine = copy.deepcopy(data)
    result, is_local = normalize_anthropic_request(_flow_stub(), data, True)
    assert result == pristine
    assert is_local is True


def test_normalize_anthropic_request_for_remote_target_leaves_payload_identical() -> None:
    data = {"model": "m", "thinking": {"type": "enabled"}, "messages": _baseline_messages()}
    pristine = copy.deepcopy(data)
    result, is_local = normalize_anthropic_request(_flow_stub({"anthropic-beta": "x"}), data, False)
    assert result == pristine
    assert result is data
    assert is_local is False
