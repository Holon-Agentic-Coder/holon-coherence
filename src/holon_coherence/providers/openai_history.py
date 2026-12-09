from __future__ import annotations

import hashlib
from typing import Any

from holon_coherence.providers._common import merge_consecutive_roles

MIN_TOOL_OUTPUT_DEDUP_CHARS = 100
MIN_MESSAGE_CONTENT_DEDUP_CHARS = 200
RECENT_UNTOUCHED_TURNS = 2


def _dedup_tool_output(
    msg_copy: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> None:
    content = msg_copy.get("content", "")
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    tool_res_id = msg_copy.get("tool_call_id", f"tool_result_{turn_idx}")
    if content_hash in seen_content_hashes and is_older_turn:
        prev_turn, _ = seen_content_hashes[content_hash]
        msg_copy["content"] = f"[Tool output omitted: identical output matches Turn {prev_turn}]"
        if stats is not None:
            stats["tool_outputs_omitted"] += 1
    else:
        seen_content_hashes[content_hash] = (turn_idx, tool_res_id)


def _dedup_message_content(
    msg_copy: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> None:
    content = msg_copy.get("content", "")
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if content_hash in seen_content_hashes and is_older_turn:
        prev_turn, _ = seen_content_hashes[content_hash]
        msg_copy["content"] = f"[Message content omitted: identical output matches Turn {prev_turn}]"
        if stats is not None:
            stats["tool_outputs_omitted"] += 1
    else:
        seen_content_hashes[content_hash] = (turn_idx, f"turn_{turn_idx}")


def _dedup_single_openai_message(
    msg: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> dict[str, Any]:
    msg_copy = dict(msg)
    role = msg_copy.get("role")
    content = msg_copy.get("content", "")
    if role == "tool" and isinstance(content, str) and len(content) > MIN_TOOL_OUTPUT_DEDUP_CHARS:
        _dedup_tool_output(msg_copy, turn_idx, is_older_turn, seen_content_hashes, stats)
    elif isinstance(content, str) and len(content) > MIN_MESSAGE_CONTENT_DEDUP_CHARS:
        _dedup_message_content(msg_copy, turn_idx, is_older_turn, seen_content_hashes, stats)
    return msg_copy


def deduplicate_openai_messages(
    messages: list[dict[str, Any]],
    enable_dedup: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    if not enable_dedup:
        return [dict(m) if isinstance(m, dict) else m for m in messages]
    cleaned: list[dict[str, Any]] = []
    turn_count = len(messages)
    for turn_idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            cleaned.append(msg)
            continue
        is_older = turn_idx < (turn_count - RECENT_UNTOUCHED_TURNS)
        cleaned.append(_dedup_single_openai_message(msg, turn_idx, is_older, seen_content_hashes, stats))
    return cleaned


def _is_clean_openai_user_message(msg: dict[str, Any]) -> bool:
    return isinstance(msg, dict) and msg.get("role") == "user"


def _calculate_openai_prefix_len(messages: list[dict[str, Any]]) -> int:
    if len(messages) > 1:
        first, second = messages[0], messages[1]
        if (
            isinstance(first, dict)
            and first.get("role") == "system"
            and isinstance(second, dict)
            and second.get("role") == "user"
        ):
            return 2
    return 1


def _find_openai_suffix_idx(messages: list[dict[str, Any]], prefix_len: int, target_idx: int) -> int | None:
    for i in range(target_idx, len(messages)):
        if _is_clean_openai_user_message(messages[i]):
            return i
    for i in range(target_idx - 1, prefix_len, -1):
        if _is_clean_openai_user_message(messages[i]):
            return i
    return None


def summarize_openai_history(
    messages: list[dict[str, Any]],
    recent_turns_to_keep: int,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    prefix_len = _calculate_openai_prefix_len(messages)
    target_idx = max(prefix_len + 1, len(messages) - recent_turns_to_keep)
    suffix_idx = _find_openai_suffix_idx(messages, prefix_len, target_idx)

    if suffix_idx is None or suffix_idx <= prefix_len:
        return messages

    prefix = messages[:prefix_len]
    suffix = messages[suffix_idx:]
    middle_count = len(messages) - len(prefix) - len(suffix)
    if middle_count <= 0:
        return messages

    if stats is not None:
        stats["turns_summarized"] += middle_count

    summary_msg = {
        "role": "assistant",
        "content": f"[Summary of omitted {middle_count} intermediate conversation turns]",
    }
    return merge_consecutive_roles([*prefix, summary_msg, *suffix])
