from __future__ import annotations

import ast
import copy
from pathlib import Path
from typing import Any

from holon_coherence.providers import openai_history
from holon_coherence.providers._common import RECENT_UNTOUCHED_TURNS
from holon_coherence.providers.openai_history import (
    deduplicate_openai_messages,
    summarize_openai_history,
)

LONG_TOOL_OUTPUT = "data " * 50


def _new_stats() -> dict[str, int]:
    return {"tool_outputs_omitted": 0, "turns_summarized": 0}


def _conversation_with_older_repeat() -> list[dict[str, Any]]:
    return [
        {"role": "user", "content": "Run tool"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "f"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": LONG_TOOL_OUTPUT},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "function": {"name": "f"}}]},
        {"role": "tool", "tool_call_id": "c2", "content": LONG_TOOL_OUTPUT},
        {"role": "assistant", "content": "Done"},
        {"role": "user", "content": "Latest query"},
    ]


def test_dedup_disabled_returns_shallow_copies_with_unchanged_content() -> None:
    messages = _conversation_with_older_repeat()
    seen: dict[str, tuple[int, str]] = {}

    result = deduplicate_openai_messages(messages, False, seen)

    assert result == messages
    assert all(copied is not original for copied, original in zip(result, messages, strict=True))
    assert result[1]["tool_calls"] is messages[1]["tool_calls"]
    assert seen == {}


def test_dedup_replaces_older_repeated_long_tool_output_and_counts_it() -> None:
    messages = _conversation_with_older_repeat()
    stats = _new_stats()

    result = deduplicate_openai_messages(messages, True, {}, stats=stats)

    assert result[4] == {
        "role": "tool",
        "tool_call_id": "c2",
        "content": "[Tool output omitted: identical output matches Turn 2]",
    }
    assert [*result[:4], *result[5:]] == [*messages[:4], *messages[5:]]
    assert stats == {"tool_outputs_omitted": 1, "turns_summarized": 0}


def test_dedup_leaves_repeat_inside_recent_turns_alone() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": "Run tool"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "f"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": LONG_TOOL_OUTPUT},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "function": {"name": "f"}}]},
        {"role": "tool", "tool_call_id": "c2", "content": LONG_TOOL_OUTPUT},
        {"role": "assistant", "content": "Done"},
    ]
    stats = _new_stats()

    result = deduplicate_openai_messages(messages, True, {}, stats=stats)

    assert RECENT_UNTOUCHED_TURNS == 2
    assert result == messages
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}


def test_dedup_does_not_mutate_input_messages() -> None:
    messages = _conversation_with_older_repeat()
    snapshot = copy.deepcopy(messages)

    deduplicate_openai_messages(messages, True, {}, stats=_new_stats())

    assert messages == snapshot


def test_summarize_replaces_middle_turns_with_one_summary_message() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "Turn 1"},
        {"role": "assistant", "content": "Turn 2"},
        {"role": "user", "content": "Turn 3"},
        {"role": "assistant", "content": "Turn 4"},
        {"role": "user", "content": "Turn 5"},
    ]
    stats = _new_stats()

    result = summarize_openai_history(messages, 1, stats=stats)

    assert result == [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "Turn 1"},
        {"role": "assistant", "content": "[Summary of omitted 3 intermediate conversation turns]"},
        {"role": "user", "content": "Turn 5"},
    ]
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 3}


def test_summarize_returns_input_unchanged_without_suffix_start() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": "Start"},
        {"role": "assistant", "content": "Step 1"},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
        {"role": "assistant", "content": "Step 2"},
        {"role": "tool", "tool_call_id": "c2", "content": "ok"},
        {"role": "assistant", "content": "Step 3"},
    ]
    stats = _new_stats()

    result = summarize_openai_history(messages, 2, stats=stats)

    assert result is messages
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}


def test_openai_history_module_contains_no_copy_import_or_deepcopy_references() -> None:
    tree = ast.parse(Path(openai_history.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "copy" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "copy"
        elif isinstance(node, ast.Attribute):
            assert node.attr != "deepcopy"
        elif isinstance(node, ast.Name):
            assert node.id != "deepcopy"
