from __future__ import annotations

from typing import Any

from holon_coherence.providers._common import RECENT_UNTOUCHED_TURNS
from holon_coherence.providers.gemini_history import (
    MIN_PART_DEDUP_CHARS,
    deduplicate_gemini_contents,
    summarize_gemini_history,
)

LONG_TEXT = "x" * (MIN_PART_DEDUP_CHARS + 1)
LONG_TOOL_OUTPUT = {"stdout": "y" * MIN_PART_DEDUP_CHARS}
OMITTED_MATCHES_TURN_0 = "[Tool output omitted: identical output matches Turn 0]"
OMITTED_MATCHES_TURN_1 = "[Tool output omitted: identical output matches Turn 1]"


def _repeated_tool_output_contents() -> list[dict[str, Any]]:
    return [
        {"role": "user", "parts": [{"text": "run it"}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "run", "response": dict(LONG_TOOL_OUTPUT)}}]},
        {"role": "model", "parts": [{"text": "run it again"}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "run", "response": dict(LONG_TOOL_OUTPUT)}}]},
        {"role": "model", "parts": [{"text": "done"}]},
        {"role": "user", "parts": [{"text": "thanks"}]},
    ]


def _alternating_contents() -> list[dict[str, Any]]:
    return [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "model", "parts": [{"text": "turn 1"}]},
        {"role": "user", "parts": [{"text": "turn 2"}]},
        {"role": "model", "parts": [{"text": "turn 3"}]},
        {"role": "user", "parts": [{"text": "turn 4"}]},
        {"role": "model", "parts": [{"text": "turn 5"}]},
        {"role": "user", "parts": [{"text": "turn 6"}]},
    ]


def test_reduction_thresholds_keep_their_values() -> None:
    assert MIN_PART_DEDUP_CHARS == 100
    assert RECENT_UNTOUCHED_TURNS == 2


def test_dedup_disabled_returns_shallow_copies_with_unchanged_content() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
        {"role": "model", "parts": [{"text": LONG_TEXT}]},
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
    ]
    seen: dict[str, tuple[int, str]] = {}
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = deduplicate_gemini_contents(contents, False, seen, stats=stats)

    assert result == contents
    assert result is not contents
    assert all(copied is not original for copied, original in zip(result, contents, strict=True))
    assert all(copied["parts"] is original["parts"] for copied, original in zip(result, contents, strict=True))
    assert seen == {}
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}


def test_older_repeated_function_response_is_replaced_by_marker() -> None:
    seen: dict[str, tuple[int, str]] = {}
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = deduplicate_gemini_contents(_repeated_tool_output_contents(), True, seen, stats=stats)

    expected = _repeated_tool_output_contents()
    expected[3]["parts"][0]["functionResponse"]["response"] = {"content": OMITTED_MATCHES_TURN_1}
    assert result == expected
    assert stats == {"tool_outputs_omitted": 1, "turns_summarized": 0}
    assert list(seen.values()) == [(1, "run")]


def test_older_repeated_text_part_is_replaced_by_marker() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
        {"role": "model", "parts": [{"text": "short"}]},
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
        {"role": "model", "parts": [{"text": "short"}]},
        {"role": "user", "parts": [{"text": "short"}]},
    ]
    seen: dict[str, tuple[int, str]] = {}
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = deduplicate_gemini_contents(contents, True, seen, stats=stats)

    assert result == [
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
        {"role": "model", "parts": [{"text": "short"}]},
        {"role": "user", "parts": [{"text": OMITTED_MATCHES_TURN_0}]},
        {"role": "model", "parts": [{"text": "short"}]},
        {"role": "user", "parts": [{"text": "short"}]},
    ]
    assert stats == {"tool_outputs_omitted": 1, "turns_summarized": 0}
    assert list(seen.values()) == [(0, "turn_0")]


def test_repeats_inside_recent_turns_are_left_alone() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": LONG_TEXT}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "run", "response": dict(LONG_TOOL_OUTPUT)}}]},
        {"role": "model", "parts": [{"text": LONG_TEXT}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "run", "response": dict(LONG_TOOL_OUTPUT)}}]},
    ]
    seen: dict[str, tuple[int, str]] = {}
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = deduplicate_gemini_contents(contents, True, seen, stats=stats)

    assert result == contents
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}
    assert sorted(seen.values()) == [(2, "turn_2"), (3, "run")]


def test_repeated_part_at_length_threshold_is_left_alone() -> None:
    at_threshold = "x" * MIN_PART_DEDUP_CHARS
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": at_threshold}]},
        {"role": "model", "parts": [{"text": at_threshold}]},
        {"role": "user", "parts": [{"text": "short"}]},
        {"role": "model", "parts": [{"text": "short"}]},
    ]
    seen: dict[str, tuple[int, str]] = {}
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = deduplicate_gemini_contents(contents, True, seen, stats=stats)

    assert result == contents
    assert seen == {}
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}


def test_deduplication_does_not_mutate_input_messages() -> None:
    contents = _repeated_tool_output_contents()
    original_turn = contents[3]
    original_part = original_turn["parts"][0]

    result = deduplicate_gemini_contents(contents, True, {})

    assert contents == _repeated_tool_output_contents()
    assert contents[3] is original_turn
    assert contents[3]["parts"][0] is original_part
    assert result[3] is not original_turn
    assert result[3]["parts"][0]["functionResponse"] is not original_part["functionResponse"]
    assert result[3]["parts"][0]["functionResponse"]["response"] == {"content": OMITTED_MATCHES_TURN_1}


def test_summary_replaces_middle_turns_and_counts_them() -> None:
    contents = _alternating_contents()
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = summarize_gemini_history(contents, 2, stats=stats)

    assert result == [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "model", "parts": [{"text": "[Summary of omitted 3 intermediate conversation turns]"}]},
        {"role": "user", "parts": [{"text": "turn 4"}]},
        {"role": "model", "parts": [{"text": "turn 5"}]},
        {"role": "user", "parts": [{"text": "turn 6"}]},
    ]
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 3}
    assert contents == _alternating_contents()


def test_summary_suffix_starts_at_later_user_turn_when_none_precedes_target() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "model", "parts": [{"text": "turn 1"}]},
        {"role": "model", "parts": [{"text": "turn 2"}]},
        {"role": "model", "parts": [{"text": "turn 3"}]},
        {"role": "user", "parts": [{"text": "turn 4"}]},
        {"role": "model", "parts": [{"text": "turn 5"}]},
    ]
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = summarize_gemini_history(contents, 3, stats=stats)

    assert result == [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "model", "parts": [{"text": "[Summary of omitted 3 intermediate conversation turns]"}]},
        {"role": "user", "parts": [{"text": "turn 4"}]},
        {"role": "model", "parts": [{"text": "turn 5"}]},
    ]
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 3}


def test_summary_merges_into_adjacent_model_turn() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "model", "parts": [{"text": "turn 0"}]},
        {"role": "user", "parts": [{"text": "turn 1"}]},
        {"role": "model", "parts": [{"text": "turn 2"}]},
        {"role": "user", "parts": [{"text": "turn 3"}]},
        {"role": "model", "parts": [{"text": "turn 4"}]},
    ]

    result = summarize_gemini_history(contents, 2)

    summary_part = {"text": "[Summary of omitted 2 intermediate conversation turns]"}
    assert result == [
        {"role": "model", "parts": [{"text": "turn 0"}, summary_part]},
        {"role": "user", "parts": [{"text": "turn 3"}]},
        {"role": "model", "parts": [{"text": "turn 4"}]},
    ]
    assert contents[0] == {"role": "model", "parts": [{"text": "turn 0"}]}


def test_summary_returns_input_unchanged_when_no_user_turn_can_start_suffix() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "model", "parts": [{"text": "turn 1"}]},
        {"role": "model", "parts": [{"text": "turn 2"}]},
        {"role": "model", "parts": [{"text": "turn 3"}]},
        {"role": "model", "parts": [{"text": "turn 4"}]},
    ]
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = summarize_gemini_history(contents, 2, stats=stats)

    assert result is contents
    assert len(result) == 5
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}


def test_summary_returns_input_unchanged_when_suffix_starts_right_after_first_turn() -> None:
    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": "turn 0"}]},
        {"role": "user", "parts": [{"text": "turn 1"}]},
        {"role": "model", "parts": [{"text": "turn 2"}]},
        {"role": "model", "parts": [{"text": "turn 3"}]},
    ]
    stats = {"tool_outputs_omitted": 0, "turns_summarized": 0}

    result = summarize_gemini_history(contents, 3, stats=stats)

    assert result is contents
    assert stats == {"tool_outputs_omitted": 0, "turns_summarized": 0}
