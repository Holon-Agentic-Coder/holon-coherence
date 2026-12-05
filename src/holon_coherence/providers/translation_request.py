from __future__ import annotations

from typing import Any

from holon_coherence.providers.translation_messages import _translate_contents, _translate_system_instruction

DEFAULT_TRANSLATED_MODEL = "default"


def _copy_json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _copy_json_value(v) for k, v in value.items()}
    return [_copy_json_value(v) for v in value] if isinstance(value, list) else value


def _translate_tools(tools: list[Any]) -> list[dict[str, Any]]:
    openai_tools: list[dict[str, Any]] = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        for fd in t.get("functionDeclarations", []):
            if not isinstance(fd, dict):
                continue
            tool_dict: dict[str, Any] = {
                "type": "function",
                "function": {"name": fd.get("name", ""), "description": fd.get("description", "")},
            }
            if "parameters" in fd and isinstance(fd["parameters"], dict):
                tool_dict["function"]["parameters"] = _copy_json_value(fd["parameters"])
            openai_tools.append(tool_dict)
    return openai_tools


def _translate_gen_config(gen_config: dict[str, Any], openai_req: dict[str, Any]) -> None:
    if "temperature" in gen_config:
        openai_req["temperature"] = gen_config["temperature"]
    if "maxOutputTokens" in gen_config:
        openai_req["max_tokens"] = gen_config["maxOutputTokens"]
    if "topP" in gen_config:
        openai_req["top_p"] = gen_config["topP"]
    if "stopSequences" in gen_config:
        openai_req["stop"] = _copy_json_value(gen_config["stopSequences"])


def translate_gemini_to_openai_request(
    gemini_req: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any]:
    openai_messages: list[dict[str, Any]] = []
    pending_tool_call_ids: dict[str, list[str]] = {}
    tool_call_counts: dict[str, int] = {}

    sys_msg = _translate_system_instruction(gemini_req)
    if sys_msg:
        openai_messages.append(sys_msg)

    contents = gemini_req.get("contents", [])
    if isinstance(contents, list):
        openai_messages.extend(_translate_contents(contents, pending_tool_call_ids, tool_call_counts))

    resolved_model = model or gemini_req.get("model") or DEFAULT_TRANSLATED_MODEL
    openai_req: dict[str, Any] = {"messages": openai_messages, "model": resolved_model}

    tools = gemini_req.get("tools")
    if isinstance(tools, list):
        openai_tools = _translate_tools(tools)
        if openai_tools:
            openai_req["tools"] = openai_tools

    gen_config = gemini_req.get("generationConfig", {})
    if isinstance(gen_config, dict):
        _translate_gen_config(gen_config, openai_req)

    return openai_req
