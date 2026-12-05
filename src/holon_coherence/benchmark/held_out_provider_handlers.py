from __future__ import annotations

from collections.abc import Callable
from typing import Any, get_type_hints

from holon_coherence.payload_cleaner import JSONContextCleaner
from holon_coherence.providers._common import parse_hostname
from holon_coherence.providers.anthropic_cache_control import (
    count_existing_cache_controls,
    sanitize_and_normalize_cache_controls,
)
from holon_coherence.providers.base import ContextCleaner
from holon_coherence.providers.registry import get_provider, resolve_provider
from holon_coherence.providers.translation_sse import translate_openai_sse_chunk_to_gemini
from holon_coherence.reduction_passes import ProviderCleanPass, ReductionPassRegistry

EPHEMERAL = {"type": "ephemeral"}
GEMINI_GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent"


def _text_block(text: str, cache_control: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "text": text, "cache_control": dict(cache_control)}


def _translated_text(text: str) -> str:
    return f'"parts": [{{"text": "{text}"}}]'


def cache_control_longer_ttl_precedes_shorter() -> bool:
    payload = {"system": [_text_block("a", EPHEMERAL), _text_block("b", {**EPHEMERAL, "ttl": "1h"})]}
    normalized = sanitize_and_normalize_cache_controls(payload)
    return "ttl" not in normalized["system"][1]["cache_control"]


def cache_control_invalid_ttl_dropped() -> bool:
    normalized = sanitize_and_normalize_cache_controls({"system": [_text_block("a", {**EPHEMERAL, "ttl": "10m"})]})
    return bool(normalized["system"][0]["cache_control"] == EPHEMERAL)


def cache_control_non_ephemeral_removed() -> bool:
    normalized = sanitize_and_normalize_cache_controls({"system": [_text_block("a", {"type": "persistent"})]})
    return "cache_control" not in normalized["system"][0]


def cache_control_capped_at_four_breakpoints() -> bool:
    messages = [{"role": "user", "content": [_text_block(str(turn), EPHEMERAL)]} for turn in range(6)]
    return count_existing_cache_controls(sanitize_and_normalize_cache_controls({"messages": messages})) == 4


def sse_translation_joins_split_line() -> bool:
    state: dict[str, Any] = {}
    head = translate_openai_sse_chunk_to_gemini('data: {"choices":[{"index":0,"delta":{"content":"hel', state)
    tail = translate_openai_sse_chunk_to_gemini('lo"}}]}\n\n', state)
    return head == "" and _translated_text("hello") in tail


def sse_translation_flush_emits_unterminated_line() -> bool:
    state: dict[str, Any] = {}
    held = translate_openai_sse_chunk_to_gemini('data: {"choices":[{"index":0,"delta":{"content":"hi"}}]}', state)
    flushed = translate_openai_sse_chunk_to_gemini("", state, flush=True)
    return held == "" and _translated_text("hi") in flushed


def provider_resolves_anthropic_url() -> bool:
    return resolve_provider("https://api.anthropic.com/v1/messages") is get_provider("anthropic")


def provider_resolves_gemini_host() -> bool:
    return resolve_provider(GEMINI_GENERATE_URL) is get_provider("gemini")


def provider_resolves_openai_compatible_url() -> bool:
    return resolve_provider("https://openrouter.ai/api/v1/chat/completions") is get_provider("openai")


def provider_resolves_by_payload_shape() -> bool:
    gemini_payload = {"contents": [{"parts": [{"text": "hi"}]}]}
    return resolve_provider("/v1/x", gemini_payload) is get_provider("gemini") and resolve_provider(
        "/v1/x", {"anthropic_version": "x"}
    ) is get_provider("anthropic")


def parse_hostname_lowercases_and_defaults_scheme() -> bool:
    return parse_hostname("API.Example.com/v1/chat") == ("api.example.com/v1/chat", "api.example.com")


def json_cleaner_satisfies_context_cleaner() -> bool:
    cleaner = JSONContextCleaner()
    return all(isinstance(getattr(cleaner, name), kind) for name, kind in get_type_hints(ContextCleaner).items())


def reduction_registry_rejects_duplicate_pass() -> bool:
    registry = ReductionPassRegistry((ProviderCleanPass(),))
    try:
        registry.register(ProviderCleanPass())
    except ValueError:
        return registry.names() == ("provider_clean",)
    return False


PROVIDER_HANDLERS: dict[str, Callable[[], bool]] = {
    "cache_control_longer_ttl_precedes_shorter": cache_control_longer_ttl_precedes_shorter,
    "cache_control_invalid_ttl_dropped": cache_control_invalid_ttl_dropped,
    "cache_control_non_ephemeral_removed": cache_control_non_ephemeral_removed,
    "cache_control_capped_at_four_breakpoints": cache_control_capped_at_four_breakpoints,
    "sse_translation_joins_split_line": sse_translation_joins_split_line,
    "sse_translation_flush_emits_unterminated_line": sse_translation_flush_emits_unterminated_line,
    "provider_resolves_anthropic_url": provider_resolves_anthropic_url,
    "provider_resolves_gemini_host": provider_resolves_gemini_host,
    "provider_resolves_openai_compatible_url": provider_resolves_openai_compatible_url,
    "provider_resolves_by_payload_shape": provider_resolves_by_payload_shape,
    "parse_hostname_lowercases_and_defaults_scheme": parse_hostname_lowercases_and_defaults_scheme,
    "json_cleaner_satisfies_context_cleaner": json_cleaner_satisfies_context_cleaner,
    "reduction_registry_rejects_duplicate_pass": reduction_registry_rejects_duplicate_pass,
}
