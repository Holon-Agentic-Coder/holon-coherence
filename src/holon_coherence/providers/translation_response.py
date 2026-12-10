from __future__ import annotations

import json
from typing import Any

from holon_coherence.providers.translation_request import _copy_json_value

GEMINI_STOP_FINISH_REASON = "STOP"
GEMINI_MAX_TOKENS_FINISH_REASON = "MAX_TOKENS"


def _parse_func_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        copied: dict[str, Any] = _copy_json_value(raw_args)
        return copied
    if isinstance(raw_args, str):
        try:
            parsed: dict[str, Any] = json.loads(raw_args)
            return parsed
        except (TypeError, ValueError):
            return {"raw": raw_args}
    return {}


def _translate_choice_parts(message: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    content = message.get("content")
    if content:
        parts.append({"text": content})

    tool_calls = message.get("tool_calls", [])
    if isinstance(tool_calls, list):
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function", {})
            fn_name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")
            parts.append({"functionCall": {"name": fn_name, "args": _parse_func_args(raw_args)}})

    if not parts:
        parts.append({"text": ""})
    return parts


def _map_finish_reason(finish_reason: Any) -> str:
    if finish_reason == "length":
        return GEMINI_MAX_TOKENS_FINISH_REASON
    return GEMINI_STOP_FINISH_REASON


def _translate_choices(choices: list[Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for idx, choice in enumerate(choices):
        if not isinstance(choice, dict):
            continue
        message = choice.get("message", {})
        parts = _translate_choice_parts(message)
        mapped_reason = _map_finish_reason(choice.get("finish_reason"))
        candidates.append(
            {
                "index": choice.get("index", idx),
                "content": {"role": "model", "parts": parts},
                "finishReason": mapped_reason,
            }
        )
    return candidates


def _translate_usage_to_gemini(usage: Any) -> dict[str, Any]:
    prompt_toks = usage.get("prompt_tokens", 0) if isinstance(usage, dict) else 0
    completion_toks = usage.get("completion_tokens", 0) if isinstance(usage, dict) else 0
    total_toks = usage.get("total_tokens", prompt_toks + completion_toks) if isinstance(usage, dict) else 0
    return {
        "promptTokenCount": prompt_toks,
        "candidatesTokenCount": completion_toks,
        "totalTokenCount": total_toks,
    }


def translate_openai_to_gemini_response(openai_resp: dict[str, Any]) -> dict[str, Any]:
    choices = openai_resp.get("choices", [])
    if isinstance(choices, list) and choices:
        candidates = _translate_choices(choices)
    else:
        candidates = [
            {
                "index": 0,
                "content": {"role": "model", "parts": [{"text": ""}]},
                "finishReason": GEMINI_STOP_FINISH_REASON,
            }
        ]

    return {
        "candidates": candidates,
        "usageMetadata": _translate_usage_to_gemini(openai_resp.get("usage", {})),
    }
