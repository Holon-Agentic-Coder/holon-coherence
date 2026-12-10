from __future__ import annotations

import hashlib
import json
from typing import Any

from holon_coherence.providers._common import RECENT_UNTOUCHED_TURNS, merge_consecutive_roles

MIN_PART_DEDUP_CHARS = 100


def _dedup_func_response(
    part_copy: dict[str, Any],
    turn_idx: int,
    is_older: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> None:
    func_resp = part_copy["functionResponse"]
    resp_data = func_resp.get("response", {})
    func_name = func_resp.get("name", f"func_{turn_idx}")
    serialized = json.dumps(resp_data, sort_keys=True) if isinstance(resp_data, dict) else str(resp_data)
    if len(serialized) > MIN_PART_DEDUP_CHARS:
        content_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        if content_hash in seen_content_hashes and is_older:
            prev_turn, _ = seen_content_hashes[content_hash]
            func_resp["response"] = {"content": f"[Tool output omitted: identical output matches Turn {prev_turn}]"}
            if stats is not None:
                stats["tool_outputs_omitted"] += 1
        else:
            seen_content_hashes[content_hash] = (turn_idx, func_name)


def _dedup_text_part(
    part_copy: dict[str, Any],
    turn_idx: int,
    is_older: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> None:
    text = part_copy.get("text", "")
    if isinstance(text, str) and len(text) > MIN_PART_DEDUP_CHARS:
        text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if text_hash in seen_content_hashes and is_older:
            prev_turn, _ = seen_content_hashes[text_hash]
            part_copy["text"] = f"[Tool output omitted: identical output matches Turn {prev_turn}]"
            if stats is not None:
                stats["tool_outputs_omitted"] += 1
        else:
            seen_content_hashes[text_hash] = (turn_idx, f"turn_{turn_idx}")


def _dedup_gemini_part(
    part: Any,
    turn_idx: int,
    is_older: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None,
) -> Any:
    if not isinstance(part, dict):
        return part
    part_copy = dict(part)
    if "functionResponse" in part_copy and isinstance(part_copy["functionResponse"], dict):
        part_copy["functionResponse"] = dict(part_copy["functionResponse"])
        _dedup_func_response(part_copy, turn_idx, is_older, seen_content_hashes, stats)
    else:
        _dedup_text_part(part_copy, turn_idx, is_older, seen_content_hashes, stats)
    return part_copy


def deduplicate_gemini_contents(
    contents: list[dict[str, Any]],
    enable_dedup: bool,
    seen_content_hashes: dict[str, tuple[int, str]],
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    if not enable_dedup:
        return [dict(t) if isinstance(t, dict) else t for t in contents]
    cleaned: list[dict[str, Any]] = []
    turn_count = len(contents)
    for turn_idx, turn in enumerate(contents):
        if not isinstance(turn, dict):
            cleaned.append(turn)
            continue
        turn_copy = dict(turn)
        is_older = turn_idx < (turn_count - RECENT_UNTOUCHED_TURNS)
        parts = turn_copy.get("parts", [])
        if isinstance(parts, list):
            turn_copy["parts"] = [_dedup_gemini_part(p, turn_idx, is_older, seen_content_hashes, stats) for p in parts]
        cleaned.append(turn_copy)
    return cleaned


def _is_clean_gemini_user_message(turn: dict[str, Any]) -> bool:
    clean: bool = isinstance(turn, dict) and turn.get("role", "user") == "user"
    return clean


def _find_gemini_suffix_idx(contents: list[dict[str, Any]], recent_turns_to_keep: int) -> int | None:
    target_idx = len(contents) - recent_turns_to_keep
    for i in range(target_idx, 0, -1):
        if _is_clean_gemini_user_message(contents[i]):
            return i
    for i in range(target_idx + 1, len(contents)):
        if _is_clean_gemini_user_message(contents[i]):
            return i
    return None


def summarize_gemini_history(
    contents: list[dict[str, Any]],
    recent_turns_to_keep: int,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    suffix_idx = _find_gemini_suffix_idx(contents, recent_turns_to_keep)
    if suffix_idx is None or suffix_idx <= 1:
        return contents

    prefix = contents[:1]
    suffix = contents[suffix_idx:]
    middle_count = len(contents) - len(prefix) - len(suffix)
    if middle_count <= 0:
        return contents

    if stats is not None:
        stats["turns_summarized"] += middle_count

    summary_msg = {
        "role": "model",
        "parts": [{"text": f"[Summary of omitted {middle_count} intermediate conversation turns]"}],
    }
    return merge_consecutive_roles([*prefix, summary_msg, *suffix])
