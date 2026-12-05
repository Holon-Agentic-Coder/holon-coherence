from __future__ import annotations

import logging
from typing import Any

from holon_coherence.providers._common import (
    TokenCounts,
    estimate_chars,
    estimate_tokens_from_chars,
    extract_user_content,
    iter_sse_chunks,
    merge_consecutive_roles,
    safe_int,
)
from holon_coherence.providers.anthropic_cache_control import (
    count_existing_cache_controls as count_existing_cache_controls,
)
from holon_coherence.providers.anthropic_cache_control import sanitize_and_normalize_cache_controls
from holon_coherence.providers.anthropic_cache_inject import inject_anthropic_cache_control
from holon_coherence.providers.anthropic_history import (
    DEFAULT_MAX_TURNS,
    DEFAULT_RECENT_TURNS_TO_KEEP,
    RECENT_UNTOUCHED_TURNS,
    deduplicate_anthropic_tool_outputs,
    summarize_anthropic_history,
)
from holon_coherence.providers.base import ContextCleaner, ProviderFormat

logger = logging.getLogger(__name__)

ANTHROPIC_CLOUD_HOSTS: tuple[str, ...] = ("api.anthropic.com", "anthropic.com")


def _parse_anthropic_sse_content_chunk(chunk: dict[str, Any], in_tool: bool, accumulated: list[str]) -> bool:
    content_block = chunk.get("content_block") or {}
    if content_block.get("type") == "tool_use":
        in_tool = True
        name = content_block.get("name", "")
        if name:
            accumulated.append(f"{name}(")

    delta = chunk.get("delta")
    if isinstance(delta, dict):
        for key in ("text", "thinking", "partial_json"):
            val = delta.get(key)
            if val:
                accumulated.append(val)

    if in_tool and chunk.get("type") == "content_block_stop":
        accumulated.append(")")
        return False
    return in_tool


def _parse_anthropic_message_start(chunk: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    message = chunk.get("message")
    if not isinstance(message, dict):
        return None, None, None
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return None, None, None

    cache_read = safe_int(usage.get("cache_read_input_tokens"))
    cache_creation = safe_int(usage.get("cache_creation_input_tokens"))
    input_tokens = safe_int(usage.get("input_tokens")) + cache_read + cache_creation
    return input_tokens, cache_read, cache_creation


def _parse_anthropic_message_delta(chunk: dict[str, Any]) -> tuple[int | None, int | None]:
    usage = chunk.get("usage")
    if not isinstance(usage, dict):
        return None, None
    out_tok = safe_int(usage.get("output_tokens")) if "output_tokens" in usage else None
    reasoning = safe_int(usage.get("thinking_tokens")) if "thinking_tokens" in usage else None
    return out_tok, reasoning


def _parse_anthropic_block_delta(chunk: dict[str, Any]) -> tuple[int, int]:
    delta = chunk.get("delta")
    if not isinstance(delta, dict):
        return 0, 0
    content_len = 0
    thinking_len = 0
    for key in ("text", "partial_json"):
        val = delta.get(key)
        if isinstance(val, str) and val:
            content_len += len(val)
    thinking = delta.get("thinking")
    if isinstance(thinking, str) and thinking:
        content_len += len(thinking)
        thinking_len += len(thinking)
    return content_len, thinking_len


def _extract_anthropic_system_prompt(system_val: Any) -> str:
    if system_val is None:
        return ""
    if isinstance(system_val, str):
        return system_val.strip()
    texts: list[str] = []
    if isinstance(system_val, list):
        for item in system_val:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                texts.append(item["text"])
    elif isinstance(system_val, dict) and isinstance(system_val.get("text"), str):
        texts.append(system_val["text"])
    return " ".join(texts).strip()


class AnthropicProvider(ProviderFormat):
    def matches(self, url: str, payload: dict[str, Any] | None = None) -> bool:
        url_lower = url.lower() if url else ""
        if url_lower and ("anthropic" in url_lower or "v1/messages" in url_lower):
            return True
        if not isinstance(payload, dict):
            return False
        if "anthropic-version" in payload or "anthropic_version" in payload or "system" in payload:
            return True
        model = payload.get("model", "")
        return isinstance(model, str) and "claude" in model.lower()

    def is_cloud_host(self, host: str) -> bool:
        return host.lower() in ANTHROPIC_CLOUD_HOSTS

    def clean(
        self,
        cleaner: ContextCleaner,
        payload: dict[str, Any],
        seen_content_hashes: dict[str, tuple[int, str]],
        stats: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        messages = payload.get("messages", [])
        if not isinstance(messages, list):
            return sanitize_and_normalize_cache_controls(payload)

        if getattr(cleaner, "enable_deduplication", True):
            messages = deduplicate_anthropic_tool_outputs(messages, seen_content_hashes, stats=stats)

        max_turns = getattr(cleaner, "max_turns", DEFAULT_MAX_TURNS)
        recent_turns_to_keep = getattr(cleaner, "recent_turns_to_keep", DEFAULT_RECENT_TURNS_TO_KEEP)
        if len(messages) > max_turns:
            messages = summarize_anthropic_history(messages, recent_turns_to_keep, stats=stats)
            messages = merge_consecutive_roles(messages)

        cleaned_payload = {**payload, "messages": messages}

        if getattr(cleaner, "enable_prompt_caching", True):
            return inject_anthropic_cache_control(cleaned_payload, stats=stats)
        return sanitize_and_normalize_cache_controls(cleaned_payload)

    def extract_sse_content(self, resp_text: str) -> str:
        accumulated: list[str] = []
        in_tool = False
        for chunk in iter_sse_chunks(resp_text):
            in_tool = _parse_anthropic_sse_content_chunk(chunk, in_tool, accumulated)
        if in_tool:
            accumulated.append(")")
        return "".join(accumulated)

    def token_counts_from_sse(self, resp_text: str, req_data: dict[str, Any]) -> TokenCounts:
        inp_tok: int | None = None
        out_tok: int | None = None
        cache_read: int | None = None
        cache_creation: int | None = None
        reasoning: int | None = None
        acc_len = 0
        acc_thinking = 0

        for chunk in iter_sse_chunks(resp_text):
            event_type = chunk.get("type")
            if event_type == "message_start":
                i, r, c = _parse_anthropic_message_start(chunk)
                if i is not None:
                    inp_tok, cache_read, cache_creation = i, r, c
            elif event_type == "message_delta":
                o, rea = _parse_anthropic_message_delta(chunk)
                if o is not None:
                    out_tok = o
                if rea is not None:
                    reasoning = rea
            elif event_type == "content_block_delta":
                clen, tlen = _parse_anthropic_block_delta(chunk)
                acc_len += clen
                acc_thinking += tlen

        input_tokens = inp_tok if inp_tok is not None else estimate_tokens_from_chars(estimate_chars(req_data))
        output_tokens = out_tok if out_tok is not None else estimate_tokens_from_chars(acc_len)
        reasoning_tokens = reasoning or estimate_tokens_from_chars(acc_thinking)

        return TokenCounts(
            input_tokens,
            output_tokens,
            cache_read or 0,
            cache_creation_tokens=cache_creation or 0,
            reasoning_tokens=reasoning_tokens,
        )

    def token_counts_from_dict(self, req_data: dict[str, Any], resp_data: dict[str, Any]) -> TokenCounts:
        input_tokens = 0
        output_tokens = 0
        cache_read = 0
        cache_creation = 0
        reasoning = 0
        parsed = False

        usage = resp_data.get("usage") if isinstance(resp_data, dict) else None
        if isinstance(usage, dict) and "input_tokens" in usage and "output_tokens" in usage:
            cache_read = safe_int(usage.get("cache_read_input_tokens"))
            cache_creation = safe_int(usage.get("cache_creation_input_tokens"))
            input_tokens = safe_int(usage.get("input_tokens")) + cache_read + cache_creation
            output_tokens = safe_int(usage.get("output_tokens"))
            reasoning = safe_int(usage.get("reasoning_tokens")) or safe_int(usage.get("thinking_tokens"))
            parsed = True

        if not parsed:
            tokens_logger = logging.getLogger("holon_coherence.parsers.tokens")
            tokens_logger.debug(
                "Provider usage dictionary missing or invalid for %s; estimating token counts from payload characters",
                "anthropic",
            )
            input_tokens = estimate_tokens_from_chars(estimate_chars(req_data))
            output_tokens = estimate_tokens_from_chars(estimate_chars(resp_data))

        return TokenCounts(
            input_tokens,
            output_tokens,
            cache_read,
            cache_creation_tokens=cache_creation,
            reasoning_tokens=reasoning,
        )

    def extract_cache_key_parts(
        self,
        payload: dict[str, Any],
        max_recent_turns: int = RECENT_UNTOUCHED_TURNS,
    ) -> tuple[str, str]:
        if not isinstance(payload, dict):
            return str(payload) if payload else "", ""
        user_content = extract_user_content(payload.get("messages"), payload.get("prompt"), max_recent_turns)
        system_prompt = _extract_anthropic_system_prompt(payload.get("system"))
        return user_content, system_prompt
