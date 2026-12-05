from __future__ import annotations

import json
from typing import Any

import pytest

from holon_coherence.providers._common import extract_item_text
from holon_coherence.providers.gemini import _extract_gemini_system_prompt, _process_gemini_candidates
from holon_coherence.providers.openai import (
    _extract_messages_system_texts,
    _extract_openai_system_prompt,
    _extract_top_system_texts,
)


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ([], []),
        (["system", None, 3], []),
        ([{"role": "user", "content": "u"}, {"role": "assistant", "content": "a"}], []),
        ([{"role": "system", "content": "s1"}], ["s1"]),
        (
            [
                {"role": "system", "content": ["a", {"text": "b"}, {"text": 1}, {"type": "image"}, 7]},
                {"role": "user", "content": "skip"},
                {"role": "system", "content": "c"},
                {"role": "system", "content": [{"text": "d"}, "e"]},
            ],
            ["a", "b", "c", "d", "e"],
        ),
        ([{"role": "system", "content": {"text": "dict"}}, {"role": "system", "content": None}], []),
        ([{"role": "system"}], []),
    ],
)
def test_messages_system_texts(messages: list[Any], expected: list[str]) -> None:
    assert _extract_messages_system_texts(messages) == expected


@pytest.mark.parametrize(
    ("system_val", "expected"),
    [
        ("top", ["top"]),
        (["a", {"text": "b"}, {"text": 2}, {"other": "x"}, None, "c"], ["a", "b", "c"]),
        ({"text": "dict"}, []),
        (None, []),
        (5, []),
    ],
)
def test_top_system_texts(system_val: Any, expected: list[str]) -> None:
    assert _extract_top_system_texts(system_val) == expected


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"messages": [{"role": "system", "content": " msg "}], "system": "top"}, "msg"),
        ({"messages": [{"role": "user", "content": "u"}], "system": ["t1", {"text": "t2"}]}, "t1 t2"),
        ({"messages": [{"role": "system", "content": {"text": "x"}}], "system": " top "}, "top"),
        ({"messages": "not a list", "system": "top"}, "top"),
        ({"messages": []}, ""),
        ({}, ""),
    ],
)
def test_openai_system_prompt_prefers_messages(payload: dict[str, Any], expected: str) -> None:
    assert _extract_openai_system_prompt(payload) == expected


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ("plain", ["plain"]),
        ({"text": "t"}, ["t"]),
        ({"text": 3}, []),
        ({"type": "tool_result", "content": "out"}, ["out"]),
        (
            {"type": "tool_result", "content": ["a", {"text": "b"}, {"type": "tool_result", "content": "c"}, 9]},
            ["a", "b", "c"],
        ),
        ({"type": "tool_result", "content": {"text": "d"}}, ["d"]),
        ({"type": "tool_result", "content": 42}, []),
        ({"type": "tool_result"}, []),
        ({"type": "tool_result", "text": "own", "content": ["sub"]}, ["own", "sub"]),
        ({"type": "text", "content": "ignored"}, []),
        (None, []),
        (12, []),
        (["list"], []),
    ],
)
def test_extract_item_text(item: Any, expected: list[str]) -> None:
    assert extract_item_text(item) == expected


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({}, ""),
        ({"system_instruction": "  snake  ", "systemInstruction": "camel"}, "snake"),
        ({"system_instruction": "", "systemInstruction": " camel "}, "camel"),
        ({"system_instruction": None, "systemInstruction": {"parts": [{"text": "p"}]}}, "p"),
        ({"systemInstruction": {"parts": [{"text": " a"}, "b", {"inline": 1}, {"text": 2}, 3, "c "]}}, "a b c"),
        ({"systemInstruction": {"parts": "not list", "text": "fallback"}}, "fallback"),
        ({"systemInstruction": {"parts": None, "text": 4}}, ""),
        ({"systemInstruction": {"text": "no parts key"}}, ""),
        ({"systemInstruction": {"parts": []}}, ""),
        ({"systemInstruction": ["list"]}, ""),
        ({"systemInstruction": 7}, ""),
    ],
)
def test_gemini_system_prompt(payload: dict[str, Any], expected: str) -> None:
    assert _extract_gemini_system_prompt(payload) == expected


def test_gemini_candidates_accumulate_text_then_function_call() -> None:
    call = {"name": "run", "args": {"cmd": "ls"}}
    candidates: list[Any] = [
        "not a dict",
        {},
        {"content": "not a dict"},
        {"content": {"parts": "not a list"}},
        {"content": {"parts": ["str part", {"text": "hi", "functionCall": call}, {"text": ""}, {"text": 5}]}},
        {"content": {"parts": [{"functionCall": "not a dict"}, {"text": "second"}]}},
    ]
    accumulated: list[str] = ["prior"]
    added = _process_gemini_candidates(candidates, accumulated)
    serialized = json.dumps(call)
    assert accumulated == ["prior", "hi", serialized, "", "second"]
    assert added == len("hi") + len(serialized) + len("second")


def test_gemini_candidates_empty() -> None:
    accumulated: list[str] = []
    assert _process_gemini_candidates([], accumulated) == 0
    assert accumulated == []
