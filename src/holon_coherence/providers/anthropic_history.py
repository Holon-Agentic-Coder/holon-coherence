from __future__ import annotations

import hashlib
import json
from typing import Any

MIN_BLOCK_DEDUP_CHARS = 100
MIN_STRING_MESSAGE_DEDUP_CHARS = 200
RECENT_UNTOUCHED_TURNS = 2
DEFAULT_MAX_TURNS = 40
DEFAULT_RECENT_TURNS_TO_KEEP = 10


def _hash_content(content: str | list[Any]) -> str | None:
    if isinstance(content, str) and len(content) > MIN_BLOCK_DEDUP_CHARS:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    if isinstance(content, list):
        serialized = json.dumps(content, sort_keys=True)
        if len(serialized) > MIN_BLOCK_DEDUP_CHARS:
            return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return None


def _dedup_tool_result_item(
    item: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> dict[str, Any]:
    item_copy = dict(item)
    tool_out = item_copy.get("content", "")
    resource_name = item_copy.get("tool_use_id", f"tool_result_{turn_idx}")
    content_hash = _hash_content(tool_out)
    if not content_hash:
        return item_copy

    if content_hash in seen_content_hashes and is_older_turn:
        prev_turn, prev_res = seen_content_hashes[content_hash]
        item_copy["content"] = f"[Tool output omitted: identical output matches Turn {prev_turn} ({prev_res})]"
        if stats is not None:
            stats["tool_outputs_omitted"] += 1
    else:
        seen_content_hashes[content_hash] = (turn_idx, resource_name)
    return item_copy


def _dedup_text_item(
    item: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> dict[str, Any]:
    item_copy = dict(item)
    text_out = item_copy.get("text", "")
    if isinstance(text_out, str) and len(text_out) > MIN_BLOCK_DEDUP_CHARS:
        content_hash = hashlib.sha256(text_out.encode("utf-8")).hexdigest()
        if content_hash in seen_content_hashes and is_older_turn:
            prev_turn, prev_res = seen_content_hashes[content_hash]
            item_copy["text"] = f"[Tool output omitted: identical output matches Turn {prev_turn} ({prev_res})]"
            if stats is not None:
                stats["tool_outputs_omitted"] += 1
        else:
            seen_content_hashes[content_hash] = (turn_idx, f"turn_{turn_idx}")
    return item_copy


def _dedup_content_block(
    item: Any,
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> Any:
    if not isinstance(item, dict):
        return item
    item_type = item.get("type")
    if item_type == "tool_result":
        return _dedup_tool_result_item(item, turn_idx, is_older_turn, seen_content_hashes, stats)
    if item_type == "text":
        return _dedup_text_item(item, turn_idx, is_older_turn, seen_content_hashes, stats)
    return dict(item)


def _dedup_single_message(
    msg: dict[str, Any],
    turn_idx: int,
    is_older_turn: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> dict[str, Any]:
    msg_copy = dict(msg)
    content = msg_copy.get("content")
    if isinstance(content, list):
        msg_copy["content"] = [
            _dedup_content_block(block, turn_idx, is_older_turn, seen_content_hashes, stats) for block in content
        ]
    elif isinstance(content, str) and len(content) > MIN_STRING_MESSAGE_DEDUP_CHARS:
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if content_hash in seen_content_hashes and is_older_turn:
            prev_turn, prev_res = seen_content_hashes[content_hash]
            msg_copy["content"] = f"[Tool output omitted: identical output matches Turn {prev_turn} ({prev_res})]"
            if stats is not None:
                stats["tool_outputs_omitted"] += 1
        else:
            seen_content_hashes[content_hash] = (turn_idx, f"turn_{turn_idx}")
    return msg_copy


def deduplicate_anthropic_tool_outputs(
    messages: list[dict[str, Any]],
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    cleaned_messages: list[dict[str, Any]] = []
    turn_count = len(messages)
    for turn_idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            cleaned_messages.append(msg)
            continue
        is_older_turn = turn_idx < (turn_count - RECENT_UNTOUCHED_TURNS)
        cleaned_messages.append(_dedup_single_message(msg, turn_idx, is_older_turn, seen_content_hashes, stats))
    return cleaned_messages


def _is_clean_anthropic_user_message(msg: dict[str, Any]) -> bool:
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return False
    content = msg.get("content")
    if isinstance(content, list):
        return not any(isinstance(item, dict) and item.get("type") == "tool_result" for item in content)
    return True


def _find_anthropic_suffix_idx(messages: list[dict[str, Any]], recent_turns_to_keep: int) -> int | None:
    target_idx = len(messages) - recent_turns_to_keep
    for i in range(target_idx, 0, -1):
        if _is_clean_anthropic_user_message(messages[i]):
            return i
    for i in range(target_idx + 1, len(messages)):
        if _is_clean_anthropic_user_message(messages[i]):
            return i
    return None


def summarize_anthropic_history(
    messages: list[dict[str, Any]],
    recent_turns_to_keep: int,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    suffix_idx = _find_anthropic_suffix_idx(messages, recent_turns_to_keep)
    if suffix_idx is None or suffix_idx <= 1:
        return messages

    prefix = messages[:1]
    suffix = messages[suffix_idx:]
    middle = messages[1:suffix_idx]

    if stats is not None:
        stats["turns_summarized"] += len(middle)

    summary_text = f"[Summary of omitted {len(middle)} intermediate conversation turns]"
    summary_msg = {"role": "assistant", "content": summary_text}
    return [*prefix, summary_msg, *suffix]
