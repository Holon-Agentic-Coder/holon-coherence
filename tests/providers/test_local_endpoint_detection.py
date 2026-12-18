from __future__ import annotations

import pytest

from holon_coherence.providers.registry import detect_provider_name

LOCAL_AUTHORITIES: tuple[str, ...] = (
    "http://127.0.0.1:8081",
    "http://localhost:8000",
    "http://127.0.0.1.nip.io:8080",
)

OPENAI_MESSAGES_PAYLOAD: dict[str, object] = {"messages": [{"role": "user", "content": "hi"}]}

LOCAL_ENDPOINT_PATH_TABLE: tuple[tuple[str, str, dict[str, object] | None], ...] = (
    ("/v1/messages", "anthropic", None),
    ("/v1beta/models/gemini-3.8-flash:streamGenerateContent?alt=sse", "gemini", None),
    ("/v1beta/models/local-model:generateContent", "gemini", None),
    ("/v1/chat/completions", "openai", OPENAI_MESSAGES_PAYLOAD),
)


@pytest.mark.parametrize("authority", LOCAL_AUTHORITIES)
@pytest.mark.parametrize(("path", "expected_provider", "payload"), LOCAL_ENDPOINT_PATH_TABLE)
def test_detect_provider_name_resolves_local_endpoint_authority_and_path(
    authority: str, path: str, expected_provider: str, payload: dict[str, object] | None
) -> None:
    assert detect_provider_name(authority + path, payload) == expected_provider


@pytest.mark.parametrize(
    ("path", "payload"), [(path, payload) for path, _expected, payload in LOCAL_ENDPOINT_PATH_TABLE]
)
def test_detect_provider_name_is_identical_across_local_authorities_for_every_path(
    path: str, payload: dict[str, object] | None
) -> None:
    results = {detect_provider_name(authority + path, payload) for authority in LOCAL_AUTHORITIES}
    assert len(results) == 1


def test_detect_provider_name_returns_unknown_for_local_health_path() -> None:
    assert detect_provider_name("http://127.0.0.1:8081/health") == "unknown"
