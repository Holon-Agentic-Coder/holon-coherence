from __future__ import annotations

from collections.abc import Iterator
from typing import Any

MAX_CACHE_BREAKPOINTS = 4
TTL_RANK_5M = 300
TTL_RANK_1H = 3600
_VALID_TTLS = ("5m", "1h")


def _parse_ttl_rank(cc: Any) -> int:
    if isinstance(cc, dict) and cc.get("ttl") == "1h":
        return TTL_RANK_1H
    return TTL_RANK_5M


def _sanitize_cache_control_block(block: dict[str, Any]) -> bool:
    cc = block.get("cache_control")
    if not isinstance(cc, dict) or cc.get("type") != "ephemeral":
        block.pop("cache_control", None)
        return False
    if "ttl" in cc and cc["ttl"] not in _VALID_TTLS:
        cc.pop("ttl", None)
    return True


def _iter_tools_holders(tools: Any) -> Iterator[dict[str, Any]]:
    if isinstance(tools, list):
        for tool in tools:
            if isinstance(tool, dict) and "cache_control" in tool:
                yield tool


def _iter_system_holders(system: Any) -> Iterator[dict[str, Any]]:
    if isinstance(system, list):
        for block in system:
            if isinstance(block, dict) and "cache_control" in block:
                yield block
    elif isinstance(system, dict) and "cache_control" in system:
        yield system


def _iter_single_message_holders(msg: dict[str, Any]) -> Iterator[dict[str, Any]]:
    if "cache_control" in msg:
        yield msg
    content = msg.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and "cache_control" in block:
                yield block
    elif isinstance(content, dict) and "cache_control" in content:
        yield content


def _iter_messages_holders(messages: Any) -> Iterator[dict[str, Any]]:
    if not isinstance(messages, list):
        return
    for msg in messages:
        if isinstance(msg, dict):
            yield from _iter_single_message_holders(msg)


def _iter_cache_control_holders(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield from _iter_tools_holders(payload.get("tools"))
    yield from _iter_system_holders(payload.get("system"))
    yield from _iter_messages_holders(payload.get("messages"))


def _copy_cc_dict(block: dict[str, Any]) -> dict[str, Any]:
    out = dict(block)
    cc = out.get("cache_control")
    if isinstance(cc, dict):
        out["cache_control"] = dict(cc)
    return out


def _clone_message_for_cache(msg: Any) -> Any:
    if not isinstance(msg, dict):
        return msg
    out = _copy_cc_dict(msg)
    content = out.get("content")
    if isinstance(content, list):
        out["content"] = [_copy_cc_dict(b) if isinstance(b, dict) else b for b in content]
    elif isinstance(content, dict):
        out["content"] = _copy_cc_dict(content)
    return out


def _clone_payload_for_cache(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    tools = out.get("tools")
    if isinstance(tools, list):
        out["tools"] = [_copy_cc_dict(t) if isinstance(t, dict) else t for t in tools]
    system = out.get("system")
    if isinstance(system, list):
        out["system"] = [_copy_cc_dict(b) if isinstance(b, dict) else b for b in system]
    elif isinstance(system, dict):
        out["system"] = _copy_cc_dict(system)
    messages = out.get("messages")
    if isinstance(messages, list):
        out["messages"] = [_clone_message_for_cache(m) for m in messages]
    return out


def _normalize_cache_controls_in_place(payload: dict[str, Any]) -> dict[str, Any]:
    raw_holders = list(_iter_cache_control_holders(payload))
    valid_holders = [h for h in raw_holders if _sanitize_cache_control_block(h)]

    for extra in valid_holders[MAX_CACHE_BREAKPOINTS:]:
        extra.pop("cache_control", None)
    kept_holders = valid_holders[:MAX_CACHE_BREAKPOINTS]

    max_allowed_rank = TTL_RANK_1H
    for holder in kept_holders:
        cc = holder.get("cache_control")
        if not isinstance(cc, dict):
            continue
        rank = _parse_ttl_rank(cc)
        if rank > max_allowed_rank:
            cc.pop("ttl", None)
            rank = TTL_RANK_5M
        if rank < max_allowed_rank:
            max_allowed_rank = rank
    return payload


def sanitize_and_normalize_cache_controls(payload: dict[str, Any]) -> dict[str, Any]:
    return _normalize_cache_controls_in_place(_clone_payload_for_cache(payload))


def _count_system_cache_controls(system: Any) -> int:
    return sum(1 for _ in _iter_system_holders(system))


def _count_tools_cache_controls(tools: Any) -> int:
    return sum(1 for _ in _iter_tools_holders(tools))


def _count_message_cache_controls(messages: Any) -> int:
    return sum(1 for _ in _iter_messages_holders(messages))


def count_existing_cache_controls(payload: dict[str, Any]) -> int:
    return (
        _count_system_cache_controls(payload.get("system"))
        + _count_tools_cache_controls(payload.get("tools"))
        + _count_message_cache_controls(payload.get("messages"))
    )
