from __future__ import annotations

import importlib
import json
from typing import Any

import pytest

from holon_coherence.providers.translation_request import translate_gemini_to_openai_request
from holon_coherence.providers.translation_response import translate_openai_to_gemini_response
from holon_coherence.providers.translation_sse import translate_openai_sse_chunk_to_gemini
from holon_coherence.proxy.addon import MitmproxyAddon
from tests.mitm_addon_doubles import DummyFlow, DummyRequest


class TestGeminiOpenAIBridge:
    def test_request_translation_basic_messages(self) -> None:
        gemini_req = {
            "systemInstruction": {"parts": [{"text": "System prompt."}]},
            "contents": [
                {"role": "user", "parts": [{"text": "Hello model"}]},
                {"role": "model", "parts": [{"text": "Hello user"}]},
            ],
            "generationConfig": {
                "temperature": 0.7,
                "maxOutputTokens": 2048,
                "topP": 0.95,
                "stopSequences": ["###"],
            },
        }
        openai_req = translate_gemini_to_openai_request(gemini_req, model="qwen2.5-coder")
        assert openai_req["model"] == "qwen2.5-coder"
        assert openai_req["temperature"] == 0.7
        assert openai_req["max_tokens"] == 2048
        assert openai_req["top_p"] == 0.95
        assert openai_req["stop"] == ["###"]

        messages = openai_req["messages"]
        assert len(messages) == 3
        assert messages[0] == {"role": "system", "content": "System prompt."}
        assert messages[1] == {"role": "user", "content": "Hello model"}
        assert messages[2] == {"role": "assistant", "content": "Hello user"}

    def test_request_translation_tool_declarations_and_calls(self) -> None:
        gemini_req = {
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "run_command",
                            "description": "Execute bash command",
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {"cmd": {"type": "STRING"}},
                                "required": ["cmd"],
                            },
                        }
                    ]
                }
            ],
            "contents": [
                {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "run_command", "args": {"cmd": "ls -la"}}}],
                },
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": "run_command", "response": {"output": "total 0"}}}],
                },
            ],
        }
        openai_req = translate_gemini_to_openai_request(gemini_req)
        assert len(openai_req["tools"]) == 1
        tool = openai_req["tools"][0]
        assert tool["type"] == "function"
        assert tool["function"]["name"] == "run_command"
        assert tool["function"]["parameters"]["required"] == ["cmd"]

        messages = openai_req["messages"]
        assert len(messages) == 2
        assistant_tool_call_msg, tool_response_msg = messages
        assert assistant_tool_call_msg["role"] == "assistant"
        assert len(assistant_tool_call_msg["tool_calls"]) == 1
        tc = assistant_tool_call_msg["tool_calls"][0]
        assert tc["function"]["name"] == "run_command"
        assert json.loads(tc["function"]["arguments"]) == {"cmd": "ls -la"}

        assert tool_response_msg["role"] == "tool"
        assert tool_response_msg["name"] == "run_command"
        assert json.loads(tool_response_msg["content"]) == {"output": "total 0"}
        assert tc["id"] == tool_response_msg["tool_call_id"]

    def test_request_translation_multi_turn_tool_call_id_alignment(self) -> None:
        gemini_req = {
            "contents": [
                {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "run_command", "args": {"cmd": "ls"}}}],
                },
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": "run_command", "response": {"output": "file.txt"}}}],
                },
                {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "run_command", "args": {"cmd": "cat file.txt"}}}],
                },
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": "run_command", "response": {"output": "hello"}}}],
                },
            ]
        }
        openai_req = translate_gemini_to_openai_request(gemini_req)
        msgs = openai_req["messages"]
        assert len(msgs) == 4
        assert msgs[0]["tool_calls"][0]["id"] == msgs[1]["tool_call_id"]
        assert msgs[2]["tool_calls"][0]["id"] == msgs[3]["tool_call_id"]
        assert msgs[0]["tool_calls"][0]["id"] != msgs[2]["tool_calls"][0]["id"]

    def test_response_translation(self) -> None:
        openai_resp = {
            "id": "chatcmpl-42",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "Running task...",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "grep_search",
                                    "arguments": '{"pattern": "def "}',
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {
                "prompt_tokens": 50,
                "completion_tokens": 25,
                "total_tokens": 75,
            },
        }
        gemini_resp = translate_openai_to_gemini_response(openai_resp)
        assert "candidates" in gemini_resp
        cand = gemini_resp["candidates"][0]
        assert cand["content"]["role"] == "model"
        parts = cand["content"]["parts"]
        assert len(parts) == 2
        assert parts[0]["text"] == "Running task..."
        assert parts[1]["functionCall"]["name"] == "grep_search"
        assert parts[1]["functionCall"]["args"] == {"pattern": "def "}
        assert cand["finishReason"] == "STOP"

        usage = gemini_resp["usageMetadata"]
        assert usage["promptTokenCount"] == 50
        assert usage["candidatesTokenCount"] == 25
        assert usage["totalTokenCount"] == 75

    def test_sse_chunk_translation(self) -> None:
        chunk = (
            'data: {"choices": [{"delta": {"content": "Hello "}}]}\n\n'
            'data: {"choices": [{"delta": {"content": "world!"}, "finish_reason": "stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        translated = translate_openai_sse_chunk_to_gemini(chunk)
        assert "data: " in translated
        lines = [line.strip() for line in translated.split("\n") if line.startswith("data: ")]
        assert len(lines) == 2

        first_data = json.loads(lines[0][len("data: ") :])
        assert first_data["candidates"][0]["content"]["parts"][0]["text"] == "Hello "

        second_data = json.loads(lines[1][len("data: ") :])
        assert second_data["candidates"][0]["content"]["parts"][0]["text"] == "world!"
        assert second_data["candidates"][0]["finishReason"] == "STOP"

    def test_gemini_bridge_model_from_url_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("AGY_MODEL", raising=False)
        monkeypatch.delenv("HOLON_LOCAL_MODEL", raising=False)
        addon = MitmproxyAddon()
        req_body = {"contents": [{"role": "user", "parts": [{"text": "Hello"}]}]}
        flow = DummyFlow(
            request=DummyRequest(
                url="http://127.0.0.1:8080/v1beta/models/qwen2.5-coder:streamGenerateContent?alt=sse",
                method="POST",
                path="/v1beta/models/qwen2.5-coder:streamGenerateContent?alt=sse",
                headers={"Content-Type": "application/json"},
                text=json.dumps(req_body),
            )
        )
        flow.provider = "gemini"
        monkeypatch.setattr(
            importlib.import_module("holon_coherence.proxy.steps.identify_provider"),
            "is_local_target",
            lambda *a, **k: True,
        )
        addon.request(flow)
        assert flow.is_gemini_bridged is True
        assert flow.request.path == "/v1/chat/completions"
        parsed_req = json.loads(flow.request.get_text())
        assert parsed_req["model"] == "qwen2.5-coder"
        assert parsed_req.get("stream") is True

    def test_sse_chunk_translation_usage_metadata(self) -> None:
        chunk = 'data: {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}}\n\n'
        translated = translate_openai_sse_chunk_to_gemini(chunk)
        assert "data: " in translated
        parsed = json.loads(translated.strip()[len("data: ") :])
        assert "usageMetadata" in parsed
        assert parsed["usageMetadata"]["promptTokenCount"] == 12
        assert parsed["usageMetadata"]["candidatesTokenCount"] == 8
        assert parsed["usageMetadata"]["totalTokenCount"] == 20

    def test_sse_chunk_translation_tool_call_fragments_and_buffering(self) -> None:
        stream_state: dict[str, Any] = {}
        name_declaration_chunk = (
            'data: {"choices": [{"delta": {"tool_calls": ['
            '{"index": 0, "function": {"name": "run_command", "arguments": ""}}]}}]}\n\n'
        )
        buffered_after_name_only = translate_openai_sse_chunk_to_gemini(
            name_declaration_chunk, stream_state=stream_state
        )
        assert buffered_after_name_only == ""

        partial_arguments_chunk = (
            'data: {"choices": [{"delta": {"tool_calls": ['
            '{"index": 0, "function": {"arguments": "{\\"cmd\\": \\"ls\\"}"}}]}}]}\n\n'
        )
        buffered_after_arguments = translate_openai_sse_chunk_to_gemini(
            partial_arguments_chunk, stream_state=stream_state
        )
        assert buffered_after_arguments == ""

        finish_tool_calls_chunk = 'data: {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}\n\n'
        emitted_on_finish = translate_openai_sse_chunk_to_gemini(finish_tool_calls_chunk, stream_state=stream_state)
        assert "data: " in emitted_on_finish
        parsed = json.loads(emitted_on_finish.strip()[len("data: ") :])
        cand = parsed["candidates"][0]
        assert cand["finishReason"] == "STOP"
        part = cand["content"]["parts"][0]
        assert part["functionCall"]["name"] == "run_command"
        assert part["functionCall"]["args"] == {"cmd": "ls"}
