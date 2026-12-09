from __future__ import annotations

from typing import Any

import pytest

from holon_coherence.providers._common import merge_consecutive_roles


def test_merge_assistant_text_and_tool_call_with_none_content() -> None:
    call_1: dict[str, Any] = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "read", "arguments": "{}"},
    }
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": "Let me check."},
        {"role": "assistant", "content": None, "tool_calls": [call_1]},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert merged[0]["role"] == "assistant"
    assert merged[0]["content"] == "Let me check."
    assert "None" not in str(merged[0]["content"])
    assert merged[0]["tool_calls"] == [call_1]


def test_merge_consecutive_tool_calls_preserves_order_and_does_not_mutate_inputs() -> None:
    call_1: dict[str, Any] = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "read", "arguments": '{"path": "a.py"}'},
    }
    call_2: dict[str, Any] = {
        "id": "call_2",
        "type": "function",
        "function": {"name": "grep", "arguments": '{"pattern": "x"}'},
    }
    prev_calls = [call_1]
    curr_calls = [call_2]
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": None, "tool_calls": prev_calls},
        {"role": "assistant", "content": None, "tool_calls": curr_calls},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert [c["id"] for c in merged[0]["tool_calls"]] == ["call_1", "call_2"]
    assert len(prev_calls) == 1
    assert len(curr_calls) == 1
    assert merged[0]["tool_calls"] is not prev_calls
    assert merged[0]["tool_calls"] is not curr_calls

    merged[0]["tool_calls"].append({"id": "call_3"})
    merged[0]["tool_calls"][0]["id"] = "mutated_1"
    merged[0]["tool_calls"][1]["id"] = "mutated_2"
    assert len(prev_calls) == 1
    assert len(curr_calls) == 1
    assert call_1["id"] == "call_1"
    assert call_2["id"] == "call_2"


def test_merge_only_prev_has_tool_calls_does_not_mutate_caller_list() -> None:
    call_1: dict[str, Any] = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "read", "arguments": "{}"},
    }
    prev_calls = [call_1]
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": None, "tool_calls": prev_calls},
        {"role": "assistant", "content": "Done."},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert merged[0]["content"] == "Done."
    assert merged[0]["tool_calls"] == [call_1]
    assert merged[0]["tool_calls"] is not prev_calls
    merged[0]["tool_calls"].append({"id": "extra"})
    merged[0]["tool_calls"][0]["id"] = "mutated"
    assert len(prev_calls) == 1
    assert call_1["id"] == "call_1"


def test_merge_only_curr_has_tool_calls_copies_without_sharing_references() -> None:
    call_2: dict[str, Any] = {
        "id": "call_2",
        "type": "function",
        "function": {"name": "write", "arguments": "{}"},
    }
    curr_calls = [call_2]
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": "Preparing write."},
        {"role": "assistant", "content": None, "tool_calls": curr_calls},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert merged[0]["content"] == "Preparing write."
    assert merged[0]["tool_calls"] == [call_2]
    assert merged[0]["tool_calls"] is not curr_calls
    merged[0]["tool_calls"].append({"id": "extra"})
    merged[0]["tool_calls"][0]["id"] = "mutated"
    assert len(curr_calls) == 1
    assert call_2["id"] == "call_2"


def test_merge_both_content_none_stays_none() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": None},
        {"role": "assistant", "content": None},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert "content" in merged[0]
    assert merged[0]["content"] is None


def test_merge_neither_has_content_key_does_not_invent_content() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "tool_calls": [{"id": "call_1"}]},
        {"role": "assistant", "tool_calls": [{"id": "call_2"}]},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert "content" not in merged[0]
    assert [c["id"] for c in merged[0]["tool_calls"]] == ["call_1", "call_2"]


def test_merge_none_or_omitted_content_with_string_returns_string_alone() -> None:
    cases: list[list[dict[str, Any]]] = [
        [{"role": "assistant", "content": None}, {"role": "assistant", "content": "hello"}],
        [{"role": "assistant", "content": "hello"}, {"role": "assistant", "content": None}],
        [{"role": "assistant"}, {"role": "assistant", "content": "hello"}],
        [{"role": "assistant", "content": "hello"}, {"role": "assistant"}],
    ]

    for messages in cases:
        merged = merge_consecutive_roles(messages)
        assert len(merged) == 1
        assert merged[0]["content"] == "hello"
        assert "None" not in str(merged[0]["content"])


def test_merge_string_and_string_joins_with_double_newline() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": "first"},
        {"role": "user", "content": "second"},
    ]

    merged = merge_consecutive_roles(messages)

    assert len(merged) == 1
    assert merged[0]["content"] == "first\n\nsecond"


def test_merge_list_and_none_content_preserves_blocks_without_mutating_caller() -> None:
    block_1: dict[str, Any] = {"type": "text", "text": "alpha"}
    block_2: dict[str, Any] = {"type": "text", "text": "beta"}

    merged_list_none = merge_consecutive_roles(
        [
            {"role": "assistant", "content": [block_1]},
            {"role": "assistant", "content": None},
        ]
    )
    assert len(merged_list_none) == 1
    assert merged_list_none[0]["content"] == [{"type": "text", "text": "alpha"}]
    merged_list_none[0]["content"][0]["text"] = "changed"
    assert block_1["text"] == "alpha"

    merged_none_list = merge_consecutive_roles(
        [
            {"role": "assistant", "content": None},
            {"role": "assistant", "content": [block_2]},
        ]
    )
    assert len(merged_none_list) == 1
    assert merged_none_list[0]["content"] == [{"type": "text", "text": "beta"}]
    merged_none_list[0]["content"][0]["text"] = "changed"
    assert block_2["text"] == "beta"


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        (
            [
                {"role": "tool", "tool_call_id": "t1", "content": "r1"},
                {"role": "tool", "tool_call_id": "t2", "content": "r2"},
            ],
            [
                {"role": "tool", "tool_call_id": "t1", "content": "r1"},
                {"role": "tool", "tool_call_id": "t2", "content": "r2"},
            ],
        ),
        (
            [
                {"role": "tool", "tool_call_id": "t1", "content": "r1"},
                {"role": "tool", "tool_call_id": "t1", "content": "r2"},
            ],
            [{"role": "tool", "tool_call_id": "t1", "content": "r1\n\nr2"}],
        ),
        (
            [
                {"role": "assistant", "content": "a1"},
                {"role": "assistant", "content": "a2"},
            ],
            [{"role": "assistant", "content": "a1\n\na2"}],
        ),
    ],
)
def test_merge_consecutive_roles_tool_call_id_handling(
    messages: list[dict[str, Any]],
    expected: list[dict[str, Any]],
) -> None:
    assert merge_consecutive_roles(messages) == expected


ALPHA_BLOCK: dict[str, Any] = {"type": "text", "text": "alpha"}
BETA_BLOCK: dict[str, Any] = {"type": "text", "text": "beta"}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (dict(ALPHA_BLOCK), [dict(BETA_BLOCK)]),
        ([dict(ALPHA_BLOCK)], dict(BETA_BLOCK)),
        ("alpha", dict(BETA_BLOCK)),
        (dict(ALPHA_BLOCK), "beta"),
    ],
    ids=["dict+list", "list+dict", "str+dict", "dict+str"],
)
def test_merge_keeps_dict_content_as_block(first: Any, second: Any) -> None:
    merged = merge_consecutive_roles([{"role": "user", "content": first}, {"role": "user", "content": second}])

    assert merged == [{"role": "user", "content": [ALPHA_BLOCK, BETA_BLOCK]}]
