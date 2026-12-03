from __future__ import annotations

import ast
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
