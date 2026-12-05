from __future__ import annotations

import json
from typing import Any


def _translate_system_instruction(gemini_req: dict[str, Any]) -> dict[str, Any] | None:
    sys_inst = gemini_req.get("systemInstruction") or gemini_req.get("system_instruction")
    if not isinstance(sys_inst, dict):
        return None
    parts = sys_inst.get("parts", [])
    sys_texts = [p["text"] for p in parts if isinstance(p, dict) and "text" in p]
    if sys_texts:
        return {"role": "system", "content": "\n\n".join(sys_texts)}
    return None


def _format_function_call(
    fc: dict[str, Any],
    pending_tool_call_ids: dict[str, list[str]],
    tool_call_counts: dict[str, int],
) -> dict[str, Any]:
    fn_name = fc.get("name", "")
    fn_args = fc.get("args", {})
    call_id = fc.get("id")
    if not call_id:
        tool_call_counts[fn_name] = tool_call_counts.get(fn_name, 0) + 1
        idx = tool_call_counts[fn_name]
        call_id = f"call_{fn_name}" if idx == 1 else f"call_{fn_name}_{idx}"
    pending_tool_call_ids.setdefault(fn_name, []).append(call_id)
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": fn_name,
            "arguments": json.dumps(fn_args) if not isinstance(fn_args, str) else fn_args,
        },
    }


class _PartCollector:
    def __init__(self, pending_ids: dict[str, list[str]], counts: dict[str, int]) -> None:
        self.pending_ids = pending_ids
        self.counts = counts
        self.text_chunks: list[str] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.tool_responses: list[dict[str, Any]] = []


def _process_content_part(
    p: dict[str, Any],
    collector: _PartCollector,
) -> None:
    if "text" in p:
        collector.text_chunks.append(str(p["text"]))
    elif "functionCall" in p:
        fc = p["functionCall"]
        if isinstance(fc, dict):
            collector.tool_calls.append(_format_function_call(fc, collector.pending_ids, collector.counts))
    elif "functionResponse" in p:
        fr = p["functionResponse"]
        if isinstance(fr, dict):
            collector.tool_responses.append(
                {
                    "name": fr.get("name", ""),
                    "response": fr.get("response", {}),
                    "id": fr.get("id"),
                }
            )


def _translate_tool_responses(
    tool_responses: list[dict[str, Any]],
    pending_tool_call_ids: dict[str, list[str]],
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for tr in tool_responses:
        resp_data = tr["response"]
        if isinstance(resp_data, dict) and "content" in resp_data:
            content = resp_data["content"]
            content_body = json.dumps(content) if not isinstance(content, str) else content
        else:
            content_body = json.dumps(resp_data) if not isinstance(resp_data, str) else resp_data

        fn_name = tr["name"]
        tool_call_id = tr.get("id")
        if not tool_call_id:
            pending = pending_tool_call_ids.get(fn_name)
            tool_call_id = pending.pop(0) if pending else f"call_{fn_name}"

        messages.append({"role": "tool", "name": fn_name, "tool_call_id": tool_call_id, "content": content_body})
    return messages


def _translate_single_content_item(
    item: dict[str, Any],
    pending_tool_call_ids: dict[str, list[str]],
    tool_call_counts: dict[str, int],
) -> list[dict[str, Any]]:
    role = item.get("role", "user")
    mapped_role = "assistant" if role in ("model", "assistant") else "user"
    parts = item.get("parts", [])

    collector = _PartCollector(pending_tool_call_ids, tool_call_counts)

    if isinstance(parts, list):
        for p in parts:
            if isinstance(p, dict):
                _process_content_part(p, collector)

    if collector.tool_responses:
        return _translate_tool_responses(collector.tool_responses, pending_tool_call_ids)

    msg: dict[str, Any] = {"role": mapped_role}
    if collector.text_chunks:
        msg["content"] = "\n".join(collector.text_chunks)
    else:
        msg["content"] = "" if not collector.tool_calls else None
    if collector.tool_calls:
        msg["tool_calls"] = collector.tool_calls
    return [msg]


def _translate_contents(
    contents: list[Any],
    pending_tool_call_ids: dict[str, list[str]],
    tool_call_counts: dict[str, int],
) -> list[dict[str, Any]]:
    openai_messages: list[dict[str, Any]] = []
    for item in contents:
        if isinstance(item, dict):
            openai_messages.extend(_translate_single_content_item(item, pending_tool_call_ids, tool_call_counts))
    return openai_messages
