from __future__ import annotations

import json
from typing import Any

from holon_coherence.providers._common import SSE_DATA_PREFIX
from holon_coherence.providers.translation_response import _map_finish_reason, _parse_func_args

SSE_DONE_LINE = "data: [DONE]"


def _buffer_tool_call(tc: dict[str, Any], stream_state: dict[str, Any]) -> None:
    fn = tc.get("function", {})
    fn_name = fn.get("name", "")
    raw_args = fn.get("arguments", "")
    idx = tc.get("index", 0)
    tool_buf = stream_state.setdefault("tool_calls", {}).setdefault(idx, {"name": "", "arguments": ""})
    if fn_name:
        tool_buf["name"] = fn_name
    if raw_args:
        tool_buf["arguments"] += raw_args


def _extract_unbuffered_tool_call(tc: dict[str, Any]) -> dict[str, Any] | None:
    fn = tc.get("function", {})
    fn_name = fn.get("name", "")
    raw_args = fn.get("arguments", "")
    if not fn_name:
        return None
    parsed_args = _parse_func_args(raw_args) if raw_args else {}
    return {"functionCall": {"name": fn_name, "args": parsed_args}}


def _flush_buffered_tool_calls(stream_state: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    buffered_calls = stream_state.pop("tool_calls", {})
    for idx in sorted(buffered_calls.keys()):
        b_call = buffered_calls[idx]
        b_name = b_call.get("name", "")
        b_args_raw = b_call.get("arguments", "{}")
        if not b_name:
            continue
        b_args = _parse_func_args(b_args_raw) if b_args_raw else {}
        parts.append({"functionCall": {"name": b_name, "args": b_args}})
    return parts


def _process_sse_choice_parts(
    choice: dict[str, Any],
    stream_state: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], str | None]:
    parts: list[dict[str, Any]] = []
    delta = choice.get("delta", {})
    if "content" in delta and delta["content"] is not None:
        parts.append({"text": delta["content"]})

    for tc in delta.get("tool_calls", []):
        if not isinstance(tc, dict):
            continue
        if stream_state is not None:
            _buffer_tool_call(tc, stream_state)
        else:
            fc_part = _extract_unbuffered_tool_call(tc)
            if fc_part:
                parts.append(fc_part)

    finish_reason = choice.get("finish_reason")
    if finish_reason == "tool_calls" and stream_state is not None:
        parts.extend(_flush_buffered_tool_calls(stream_state))

    return parts, finish_reason


def _build_gemini_candidate_chunk(
    choice: dict[str, Any],
    stream_state: dict[str, Any] | None,
) -> dict[str, Any]:
    parts, finish_reason = _process_sse_choice_parts(choice, stream_state)
    cand: dict[str, Any] = {}
    if parts:
        cand["content"] = {"role": "model", "parts": parts}
    if finish_reason:
        cand["finishReason"] = _map_finish_reason(finish_reason)
    return cand


def _translate_sse_usage(usage: dict[str, Any]) -> dict[str, Any]:
    return {
        "promptTokenCount": usage.get("prompt_tokens", 0),
        "candidatesTokenCount": usage.get("completion_tokens", 0),
        "totalTokenCount": usage.get("total_tokens", 0),
    }


def _process_single_sse_payload(
    payload_str: str,
    stream_state: dict[str, Any] | None,
    output_lines: list[str],
) -> None:
    try:
        chunk_json = json.loads(payload_str)
    except (TypeError, ValueError):
        return
    if not isinstance(chunk_json, dict):
        return

    usage = chunk_json.get("usage")
    usage_metadata = _translate_sse_usage(usage) if isinstance(usage, dict) else None
    choices = chunk_json.get("choices", [])
    if not choices and usage_metadata:
        output_lines.append(f"data: {json.dumps({'usageMetadata': usage_metadata})}")
        return

    for choice in choices:
        cand = _build_gemini_candidate_chunk(choice, stream_state)
        if cand:
            payload: dict[str, Any] = {"candidates": [cand]}
            if usage_metadata:
                payload["usageMetadata"] = usage_metadata
                usage_metadata = None
            output_lines.append(f"data: {json.dumps(payload)}")
        elif usage_metadata:
            output_lines.append(f"data: {json.dumps({'usageMetadata': usage_metadata})}")
            usage_metadata = None


def translate_openai_sse_chunk_to_gemini(
    chunk_str: str,
    stream_state: dict[str, Any] | None = None,
    *,
    flush: bool = False,
) -> str:
    output_lines: list[str] = []
    if stream_state is not None:
        lines = (stream_state.pop("line_buffer", "") + chunk_str).split("\n")
        if not flush:
            stream_state["line_buffer"] = lines.pop()
    else:
        lines = chunk_str.split("\n")
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == SSE_DONE_LINE:
            continue
        if stripped.startswith(SSE_DATA_PREFIX):
            payload_str = stripped[len(SSE_DATA_PREFIX) :].strip()
            if payload_str:
                _process_single_sse_payload(payload_str, stream_state, output_lines)

    if not output_lines:
        return ""
    return "\n\n".join(output_lines) + "\n\n"
