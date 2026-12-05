from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from holon_coherence.providers._common import merge_consecutive_roles
from holon_coherence.scrubbing import scrub_payload, scrub_string

REDACTED = "[REDACTED]"
NESTING_PAST_DEPTH_LIMIT = 51


def scrub_payload_redacts_x_api_key() -> bool:
    return bool(scrub_payload({"x-api-key": "abc123"})["x-api-key"] == REDACTED)


def scrub_payload_redacts_openai_api_key() -> bool:
    return bool(scrub_payload({"openai_api_key": "abc123"})["openai_api_key"] == REDACTED)


def scrub_string_redacts_query_secrets() -> bool:
    scrubbed = scrub_string("https://h/cb?client_secret=abc&password=hunter2")
    client_secrets = parse_qs(urlsplit(scrubbed).query).get("client_secret", [])
    return "hunter2" not in scrubbed and "abc" not in client_secrets


def scrub_payload_redacts_past_depth_limit() -> bool:
    data: dict[str, Any] = {"password": "p"}
    for _ in range(NESTING_PAST_DEPTH_LIMIT):
        data = {"a": data}
    return '"p"' not in json.dumps(scrub_payload(data))


def merge_roles_keeps_tool_calls() -> bool:
    merged = merge_consecutive_roles(
        [
            {"role": "assistant", "content": "a"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "t1"}]},
        ]
    )
    return (
        len(merged) == 1
        and "None" not in str(merged[0].get("content"))
        and merged[0].get("tool_calls") == [{"id": "t1"}]
    )


DEFECT_HANDLERS: dict[str, Callable[[], bool]] = {
    "defect_scrub_payload_x_api_key": scrub_payload_redacts_x_api_key,
    "defect_scrub_payload_openai_api_key": scrub_payload_redacts_openai_api_key,
    "defect_scrub_string_query_secrets": scrub_string_redacts_query_secrets,
    "defect_scrub_payload_depth_fails_open": scrub_payload_redacts_past_depth_limit,
    "defect_merge_roles_drops_tool_calls": merge_roles_keeps_tool_calls,
}
