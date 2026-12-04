from __future__ import annotations

from typing import Any

from holon_coherence.providers.anthropic_cache_control import (
    MAX_CACHE_BREAKPOINTS,
    TTL_RANK_1H,
    _iter_cache_control_holders,
    _normalize_cache_controls_in_place,
    _parse_ttl_rank,
    count_existing_cache_controls,
    sanitize_and_normalize_cache_controls,
)


def _assign_injected_cache_control(payload: dict[str, Any], target_block: dict[str, Any]) -> None:
    target_block["cache_control"] = {"type": "ephemeral"}
    holders = list(_iter_cache_control_holders(payload))
    idx = next((i for i, h in enumerate(holders) if h is target_block), -1)
    if idx < 0:
        return
    upstream_all_1h = all(_parse_ttl_rank(h.get("cache_control")) == TTL_RANK_1H for h in holders[:idx])
    downstream_has_1h = any(_parse_ttl_rank(h.get("cache_control")) == TTL_RANK_1H for h in holders[idx + 1 :])
    if upstream_all_1h and downstream_has_1h:
        target_block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}


def _inject_system_cache(payload: dict[str, Any]) -> bool:
    system = payload.get("system")
    if isinstance(system, list) and system:
        last_sys = system[-1]
        if isinstance(last_sys, dict) and "cache_control" not in last_sys:
            _assign_injected_cache_control(payload, last_sys)
            return True
    elif isinstance(system, str):
        block: dict[str, Any] = {"type": "text", "text": system}
        payload["system"] = [block]
        _assign_injected_cache_control(payload, block)
        return True
    return False


def _inject_tools_cache(payload: dict[str, Any]) -> bool:
    tools = payload.get("tools")
    if isinstance(tools, list) and tools:
        last_tool = tools[-1]
        if isinstance(last_tool, dict) and "cache_control" not in last_tool:
            _assign_injected_cache_control(payload, last_tool)
            return True
    return False


def _inject_messages_cache(payload: dict[str, Any]) -> bool:
    messages = payload.get("messages", [])
    if isinstance(messages, list) and len(messages) >= 2:
        target_msg = messages[-2]
        if isinstance(target_msg, dict) and "cache_control" not in target_msg:
            content = target_msg.get("content")
            if isinstance(content, list) and content:
                last_block = content[-1]
                if isinstance(last_block, dict) and "cache_control" not in last_block:
                    _assign_injected_cache_control(payload, last_block)
                    return True
            elif isinstance(content, str):
                block: dict[str, Any] = {"type": "text", "text": content}
                target_msg["content"] = [block]
                _assign_injected_cache_control(payload, block)
                return True
    return False


def inject_anthropic_cache_control(payload: dict[str, Any], stats: dict[str, int] | None = None) -> dict[str, Any]:
    payload = sanitize_and_normalize_cache_controls(payload)
    existing_count = count_existing_cache_controls(payload)
    budget = MAX_CACHE_BREAKPOINTS - existing_count
    if budget <= 0:
        return payload

    injected = 0
    if _inject_system_cache(payload):
        budget -= 1
        injected += 1

    if budget > 0 and _inject_tools_cache(payload):
        budget -= 1
        injected += 1

    if budget > 0 and _inject_messages_cache(payload):
        budget -= 1
        injected += 1

    _normalize_cache_controls_in_place(payload)
    if stats is not None:
        stats["cache_control_injected"] += injected
    return payload
