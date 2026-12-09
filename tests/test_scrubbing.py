from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import holon_coherence.proxy.scrubbing as proxy_scrubbing
import holon_coherence.scrubbing as leaf
from holon_coherence.scrubbing import (
    REDACTED_SECRET_VALUE,
    REDACTED_VALUE,
    scrub_headers,
    scrub_payload,
    scrub_string,
)

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "src" / "holon_coherence"


def _imported_modules(path: Path) -> list[tuple[str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend((alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.append((node.module or "", node.level))
    return modules


def test_scrub_string_redacts_url_query_secret() -> None:
    url = "https://api.example.com/v1/chat?key=AIzaSyA1234567890123456789012345678901&other=val"
    cleaned = scrub_string(url)
    assert f"?key={REDACTED_VALUE}" in cleaned
    assert "AIzaSy" not in cleaned
    assert "other=val" in cleaned


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz123456789",
        "sk-proj-abcdefghijklmnopqrstuvwxyz123456789",
        "ghp_" + "a" * 36,
        "AKIA" + "A" * 16,
        "hf_" + "b" * 34,
        "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
    ],
)
def test_scrub_string_redacts_provider_keys(secret: str) -> None:
    assert scrub_string(secret) == REDACTED_SECRET_VALUE


def test_scrub_string_leaves_plain_text_untouched() -> None:
    text = "hello world, nothing to hide here"
    assert scrub_string(text) == text


def test_scrub_headers_redacts_secret_names_case_insensitively() -> None:
    scrubbed = scrub_headers(
        {
            "Authorization": "Bearer abc",
            "x-api-key": "secret_key_abc",
            "Cookie": "session=1",
            "Content-Type": "application/json",
        }
    )
    assert scrubbed == {
        "authorization": REDACTED_VALUE,
        "x-api-key": REDACTED_VALUE,
        "cookie": REDACTED_VALUE,
        "content-type": "application/json",
    }


def test_scrub_payload_recurses_dicts_lists_and_secret_keys() -> None:
    data = {
        "api_key": "supersecret",
        "nested": {"safe": "hello", "items": ["sk-ant-abcdefghijklmnopqrstuvwxyz12345", ("world",)]},
    }
    scrubbed = scrub_payload(data)
    assert scrubbed == {
        "api_key": REDACTED_VALUE,
        "nested": {"safe": "hello", "items": [REDACTED_SECRET_VALUE, ("world",)]},
    }
    assert data["api_key"] == "supersecret"


def test_proxy_scrubbing_reexports_identical_objects() -> None:
    assert set(proxy_scrubbing.__all__) == set(leaf.__all__)
    for name in leaf.__all__:
        assert getattr(proxy_scrubbing, name) is getattr(leaf, name)


def test_leaf_scrubbing_has_no_internal_imports() -> None:
    for module, level in _imported_modules(PACKAGE_ROOT / "scrubbing.py"):
        assert level == 0
        assert module != "holon_coherence"
        assert not module.startswith("holon_coherence.")


def test_hybrid_cache_does_not_import_proxy() -> None:
    for module, _ in _imported_modules(PACKAGE_ROOT / "hybrid_cache.py"):
        assert module != "holon_coherence.proxy"
        assert not module.startswith("holon_coherence.proxy.")


def test_scrub_payload_redacts_x_api_key_and_header_secret_names() -> None:
    payload = {
        "x-api-key": "secret-1",
        "X-API-KEY": "secret-2",
        "x_api_key": "secret-3",
        "holon-agent-key": "secret-4",
        "model": "gpt-4o",
    }
    scrubbed_payload = scrub_payload(payload)
    scrubbed_headers = scrub_headers(payload)
    for key in ("x-api-key", "X-API-KEY", "x_api_key", "holon-agent-key"):
        assert scrubbed_payload[key] == REDACTED_VALUE
        assert scrubbed_headers[key.lower()] == REDACTED_VALUE
    assert scrubbed_payload["model"] == "gpt-4o"


@pytest.mark.parametrize(
    "key",
    [
        "openai_api_key",
        "openai-api-key",
        "x-anthropic-api-key",
        "x-goog-api-key",
        "custom_provider_api_key",
    ],
)
def test_scrub_payload_redacts_provider_prefixed_api_keys(key: str) -> None:
    payload = {
        key: "secret-val",
        "max_tokens": 1024,
        "input_tokens": 42,
        "output_tokens": 17,
    }
    scrubbed = scrub_payload(payload)
    assert scrubbed[key] == REDACTED_VALUE
    assert scrubbed["max_tokens"] == 1024
    assert scrubbed["input_tokens"] == 42
    assert scrubbed["output_tokens"] == 17


@pytest.mark.parametrize(
    "param",
    [
        "client_secret",
        "client-secret",
        "password",
        "passwd",
        "CLIENT_SECRET",
        "PASSWORD",
    ],
)
def test_scrub_string_redacts_client_secret_and_password_query_params(param: str) -> None:
    first_pos = f"https://auth.example.com/cb?{param}=hunter2&state=ok"
    second_pos = f"https://auth.example.com/cb?state=ok&{param}=hunter2&scope=read"
    cleaned_first = scrub_string(first_pos)
    cleaned_second = scrub_string(second_pos)
    assert f"?{param}={REDACTED_VALUE}" in cleaned_first
    assert "hunter2" not in cleaned_first
    assert "state=ok" in cleaned_first
    assert f"&{param}={REDACTED_VALUE}" in cleaned_second
    assert "hunter2" not in cleaned_second
    assert "state=ok" in cleaned_second
    assert "scope=read" in cleaned_second


def test_scrub_payload_fails_closed_at_max_depth() -> None:
    assert scrub_payload({"password": "p"}, max_depth=0) == REDACTED_VALUE
    assert scrub_payload({"a": "b"}, max_depth=-1) == REDACTED_VALUE
    deep: dict[str, object] = {"password": "p"}
    for _ in range(51):
        deep = {"nest": deep}
    rendered = json.dumps(scrub_payload(deep))
    assert '"p"' not in rendered
    assert REDACTED_VALUE in rendered


@pytest.mark.parametrize(
    "key",
    [
        "aws_secret_access_key",
        "AWS_SECRET_ACCESS_KEY",
        "aws-secret-access-key",
        "aws_secret_key",
        "secret_access_key",
        "github_token",
        "GITHUB-TOKEN",
        "bearer_token",
        "oauth_token",
        "db_password",
        "DB-PASSWORD",
    ],
)
def test_scrub_payload_redacts_aws_token_and_password_keys(key: str) -> None:
    assert scrub_payload({key: "abc123"})[key] == REDACTED_VALUE


def test_scrub_payload_preserves_usage_counts_and_benign_keys() -> None:
    payload: dict[str, object] = {
        "max_tokens": 1024,
        "input_tokens": 42,
        "output_tokens": 17,
        "total_tokens": 59,
        "budget_tokens": 2048,
        "max_completion_tokens": 512,
        "cache_read_input_tokens": 128,
        "token_count": 10,
        "tokens": 5,
        "author": "alice",
        "authenticity": "verified",
    }
    assert scrub_payload(payload) == payload


@pytest.mark.parametrize(
    "key",
    [
        "webhook_secret",
        "WEBHOOK_SECRET",
        "signing-secret",
        "githubToken",
        "webhookSecret",
        "dbPassword",
        "nextPageToken",
    ],
)
def test_scrub_payload_redacts_prefixed_secret_and_camel_case_keys(key: str) -> None:
    assert scrub_payload({key: "abc123"}) == {key: REDACTED_VALUE}


@pytest.mark.parametrize(
    "key",
    [
        "maxTokens",
        "inputTokens",
        "outputTokens",
        "max_tokens",
        "input_tokens",
        "token_count",
        "tokens",
        "secrets",
        "secretary",
        "isSecretary",
        "author",
        "authenticity",
    ],
)
def test_scrub_payload_preserves_plural_and_benign_key_values(key: str) -> None:
    assert scrub_payload({key: "abc123"}) == {key: "abc123"}


def test_scrub_headers_still_redacts_webhook_secret_and_camel_case_token() -> None:
    assert scrub_headers({"webhook_secret": "abc123", "githubToken": "abc123"}) == {
        "webhook_secret": REDACTED_VALUE,
        "githubtoken": REDACTED_VALUE,
    }


def test_scrub_string_redacts_refresh_and_id_token_query_probe() -> None:
    cleaned = scrub_string("https://h/cb?refresh_token=abc123&id_token=zzz999")
    assert "abc123" not in cleaned
    assert "zzz999" not in cleaned
    assert f"?refresh_token={REDACTED_VALUE}&id_token={REDACTED_VALUE}" in cleaned


@pytest.mark.parametrize(
    "param",
    [
        "token",
        "refresh_token",
        "id_token",
        "access_token",
        "auth_token",
        "session_token",
        "id-token",
    ],
)
def test_scrub_string_redacts_token_suffix_query_params(param: str) -> None:
    cleaned = scrub_string(f"https://h/cb?{param}=TOPSECRET&state=ok")
    assert "TOPSECRET" not in cleaned
    assert f"?{param}={REDACTED_VALUE}" in cleaned
    assert "state=ok" in cleaned


def test_scrub_string_redacts_url_userinfo_password() -> None:
    https_cleaned = scrub_string("https://user:hunter2@host/path")
    assert "hunter2" not in https_cleaned
    assert https_cleaned == f"https://user:{REDACTED_VALUE}@host/path"

    pg_cleaned = scrub_string("postgresql://admin:TOPSECRET@db.internal:5432/app?refresh_token=abc123")
    assert "TOPSECRET" not in pg_cleaned
    assert "abc123" not in pg_cleaned
    assert pg_cleaned == f"postgresql://admin:{REDACTED_VALUE}@db.internal:5432/app?refresh_token={REDACTED_VALUE}"


@pytest.mark.parametrize(
    "text",
    [
        "http://host:8080/a@b",
        "a:b@c.com",
        "git@github.com:o/r.git",
        "https://user@host/p",
    ],
)
def test_scrub_string_preserves_non_userinfo_urls_and_text(text: str) -> None:
    assert scrub_string(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "https://h/cb#access_token=abc123&token_type=bearer",
        "password=hunter2&user=bob",
        "https://:hunter2@host/path",
    ],
)
def test_scrub_string_redacts_fragment_leading_form_and_empty_user_secrets(text: str) -> None:
    cleaned = scrub_string(text)
    assert "abc123" not in cleaned
    assert "hunter2" not in cleaned


def test_scrub_headers_decodes_bytes_pairs() -> None:
    headers = [(b"authorization", b"Bearer abc123"), (b"content-type", b"application/json")]
    assert scrub_headers(headers) == {"authorization": REDACTED_VALUE, "content-type": "application/json"}
