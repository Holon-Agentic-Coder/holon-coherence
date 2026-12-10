from __future__ import annotations

import logging
from typing import Any

from holon_coherence.providers._common import (
    DEFAULT_MAX_TURNS,
    DEFAULT_RECENT_TURNS_TO_KEEP,
    RECENT_UNTOUCHED_TURNS,
    TokenCounts,
    estimate_chars,
    estimate_tokens_from_chars,
    extract_user_content,
    iter_sse_chunks,
    safe_int,
)
from holon_coherence.providers.base import ContextCleaner, ProviderFormat
from holon_coherence.providers.openai_history import (
    deduplicate_openai_messages,
    summarize_openai_history,
)

logger = logging.getLogger(__name__)

OPENAI_URL_PATTERNS: tuple[str, ...] = (
    "openai",
    "openrouter",
    "deepseek",
    "groq",
    "together",
    "mistral",
    "fireworks",
    "ollama",
    "vllm",
    "lmstudio",
    "chat/completions",
    "v1/completions",
)


def _process_tool_calls_delta(tool_calls: list[Any], in_tool: bool, accumulated: list[str]) -> bool:
    curr_tool = in_tool
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function")
        if not isinstance(fn, dict):
            continue
        fn_name = fn.get("name", "")
        args = fn.get("arguments", "")
        if fn_name:
            if curr_tool:
                accumulated.append(")")
            accumulated.append(f"{fn_name}(")
            curr_tool = True
        if args:
            accumulated.append(args)
    return curr_tool


def _process_choice_delta(choice: dict[str, Any], in_tool: bool, accumulated: list[str]) -> bool:
    curr_tool = in_tool
    delta = choice.get("delta")
    if isinstance(delta, dict):
        content = delta.get("content")
        if isinstance(content, str):
            if curr_tool:
                accumulated.append(")")
                curr_tool = False
            accumulated.append(content)

        tool_calls = delta.get("tool_calls")
        if isinstance(tool_calls, list):
            curr_tool = _process_tool_calls_delta(tool_calls, curr_tool, accumulated)

    if choice.get("finish_reason") in ("tool_calls", "stop") and curr_tool:
        accumulated.append(")")
        curr_tool = False
    return curr_tool


def _parse_openai_usage(usage: dict[str, Any]) -> tuple[int, int, int, int]:
    inp = safe_int(usage.get("prompt_tokens"))
    out = safe_int(usage.get("completion_tokens"))
    cached = 0
    prompt_details = usage.get("prompt_tokens_details")
    if isinstance(prompt_details, dict) and "cached_tokens" in prompt_details:
        cached = safe_int(prompt_details.get("cached_tokens"))
    elif "cached_tokens" in usage:
        cached = safe_int(usage.get("cached_tokens"))

    reasoning = 0
    comp_details = usage.get("completion_tokens_details")
    if isinstance(comp_details, dict) and "reasoning_tokens" in comp_details:
        reasoning = safe_int(comp_details.get("reasoning_tokens"))
    return inp, out, cached, reasoning


def _text_of(item: Any) -> str | None:
    if isinstance(item, str):
        return item
    if isinstance(item, dict) and isinstance(item.get("text"), str):
        text: str = item["text"]
        return text
    return None


def _collect_texts(items: list[Any]) -> list[str]:
    return [text for item in items if (text := _text_of(item)) is not None]


def _extract_messages_system_texts(messages: list[Any]) -> list[str]:
    texts: list[str] = []
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "system":
            continue
        texts.extend(_extract_top_system_texts(msg.get("content")))
    return texts


def _extract_top_system_texts(system_val: Any) -> list[str]:
    if isinstance(system_val, str):
        return [system_val]
    if isinstance(system_val, list):
        return _collect_texts(system_val)
    return []


def _extract_openai_system_prompt(payload: dict[str, Any]) -> str:
    messages = payload.get("messages")
    system_texts: list[str] = []
    if isinstance(messages, list):
        system_texts = _extract_messages_system_texts(messages)
    if not system_texts and "system" in payload:
        system_texts = _extract_top_system_texts(payload.get("system"))
    return " ".join(system_texts).strip()


def _parse_openai_delta_len(delta: dict[str, Any]) -> int:
    acc_len = 0
    txt = delta.get("content")
    if isinstance(txt, str) and txt:
        acc_len += len(txt)
    tool_calls = delta.get("tool_calls")
    if isinstance(tool_calls, list):
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function")
            if isinstance(fn, dict):
                fn_name = fn.get("name")
                if isinstance(fn_name, str) and fn_name:
                    acc_len += len(fn_name)
                args = fn.get("arguments")
                if isinstance(args, str) and args:
                    acc_len += len(args)
    return acc_len


class OpenAIProvider(ProviderFormat):
    def matches(self, url: str, payload: dict[str, Any] | None = None) -> bool:
        url_lower = url.lower() if url else ""
        if url_lower and any(p in url_lower for p in OPENAI_URL_PATTERNS):
            return True
        return isinstance(payload, dict) and ("messages" in payload or "prompt" in payload)

    def clean(
        self,
        cleaner: ContextCleaner,
        payload: dict[str, Any],
        seen_content_hashes: dict[str, tuple[int, str]],
        stats: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        messages = payload.get("messages", [])
        if not isinstance(messages, list):
            return payload

        enable_dedup = getattr(cleaner, "enable_deduplication", True)
        cleaned_messages = deduplicate_openai_messages(messages, enable_dedup, seen_content_hashes, stats=stats)

        max_turns = getattr(cleaner, "max_turns", DEFAULT_MAX_TURNS)
        recent_turns_to_keep = getattr(cleaner, "recent_turns_to_keep", DEFAULT_RECENT_TURNS_TO_KEEP)
        if len(cleaned_messages) > max_turns:
            cleaned_messages = summarize_openai_history(cleaned_messages, recent_turns_to_keep, stats=stats)

        return {**payload, "messages": cleaned_messages}

    def extract_sse_content(self, resp_text: str) -> str:
        accumulated: list[str] = []
        in_tool = False
        for chunk in iter_sse_chunks(resp_text):
            choices = chunk.get("choices")
            if isinstance(choices, list):
                for choice in choices:
                    if isinstance(choice, dict):
                        in_tool = _process_choice_delta(choice, in_tool, accumulated)
        if in_tool:
            accumulated.append(")")
        return "".join(accumulated)

    def token_counts_from_sse(self, resp_text: str, req_data: dict[str, Any]) -> TokenCounts:
        inp_tok: int | None = None
        out_tok: int | None = None
        cached_tok: int | None = None
        reasoning_tok: int | None = None
        acc_len = 0

        for chunk in iter_sse_chunks(resp_text):
            usage = chunk.get("usage")
            if isinstance(usage, dict):
                i, o, c, r = _parse_openai_usage(usage)
                inp_tok, out_tok, cached_tok, reasoning_tok = i, o, c, r
            choices = chunk.get("choices")
            if isinstance(choices, list):
                for ch in choices:
                    if isinstance(ch, dict) and isinstance(ch.get("delta"), dict):
                        acc_len += _parse_openai_delta_len(ch["delta"])

        input_tokens = inp_tok if inp_tok is not None else estimate_tokens_from_chars(estimate_chars(req_data))
        output_tokens = out_tok if out_tok is not None else estimate_tokens_from_chars(acc_len)

        return TokenCounts(
            input_tokens,
            output_tokens,
            cached_tok or 0,
            cache_creation_tokens=0,
            reasoning_tokens=reasoning_tok or 0,
        )

    def token_counts_from_dict(self, req_data: dict[str, Any], resp_data: dict[str, Any]) -> TokenCounts:
        input_tokens = 0
        output_tokens = 0
        cache_read = 0
        reasoning = 0
        parsed = False

        usage = resp_data.get("usage") if isinstance(resp_data, dict) else None
        if isinstance(usage, dict) and "prompt_tokens" in usage and "completion_tokens" in usage:
            input_tokens, output_tokens, cache_read, reasoning = _parse_openai_usage(usage)
            parsed = True

        if not parsed:
            tokens_logger = logging.getLogger("holon_coherence.parsers.tokens")
            tokens_logger.debug(
                "Provider usage dictionary missing or invalid for %s; estimating token counts from payload characters",
                "openai",
            )
            input_tokens = estimate_tokens_from_chars(estimate_chars(req_data))
            output_tokens = estimate_tokens_from_chars(estimate_chars(resp_data))

        return TokenCounts(
            input_tokens,
            output_tokens,
            cache_read,
            cache_creation_tokens=0,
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
        system_prompt = _extract_openai_system_prompt(payload)
        return user_content, system_prompt
