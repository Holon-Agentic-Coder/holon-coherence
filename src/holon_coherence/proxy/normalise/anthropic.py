from __future__ import annotations

from typing import Any

from holon_coherence.proxy.routing import is_local_target

__all__ = ["normalize_anthropic_request"]

UNSUPPORTED_LOCAL_ANTHROPIC_TOP_LEVEL_KEYS = (
    "thinking",
    "output_config",
    "context_management",
)
CACHE_CONTROL_KEY = "cache_control"
ANTHROPIC_BETA_HEADER = "anthropic-beta"


def _pop_cache_control(value: Any) -> None:
    if isinstance(value, list):
        for part in value:
            if isinstance(part, dict):
                part.pop(CACHE_CONTROL_KEY, None)
    elif isinstance(value, dict):
        value.pop(CACHE_CONTROL_KEY, None)


def _strip_message_cache_control(messages: Any) -> None:
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, dict):
                msg.pop(CACHE_CONTROL_KEY, None)
                _pop_cache_control(msg.get("content"))


def _strip_tool_cache_control(tools: Any) -> None:
    if isinstance(tools, list):
        for tool in tools:
            if isinstance(tool, dict):
                tool.pop(CACHE_CONTROL_KEY, None)


def _drop_beta_headers(flow: Any) -> None:
    req = getattr(flow, "request", None)
    if req is not None and hasattr(req, "headers") and req.headers is not None:
        headers = req.headers
        if hasattr(headers, "keys"):
            for k in list(headers.keys()):
                if str(k).lower() == ANTHROPIC_BETA_HEADER:
                    del headers[k]


def normalize_anthropic_request(
    flow: Any,
    data: dict[str, Any],
    is_local: bool | None = None,
) -> tuple[dict[str, Any], bool]:
    if is_local is None:
        is_local = is_local_target(flow)

    if not is_local:
        return data, False

    for unsupported_key in UNSUPPORTED_LOCAL_ANTHROPIC_TOP_LEVEL_KEYS:
        data.pop(unsupported_key, None)

    _strip_message_cache_control(data.get("messages"))
    _pop_cache_control(data.get("system"))
    _strip_tool_cache_control(data.get("tools"))
    _drop_beta_headers(flow)

    return data, True
