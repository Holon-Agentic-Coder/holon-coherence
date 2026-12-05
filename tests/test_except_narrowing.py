from __future__ import annotations

import ast
import json
import logging
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import pytest

from holon_coherence import payload_cleaner
from holon_coherence.commands import ab_test, ca
from holon_coherence.commands import metrics as metrics_command
from holon_coherence.hybrid_cache import HybridCacheStore, scrub_sensitive_data
from holon_coherence.metrics import aggregation
from holon_coherence.providers import registry, translation_response, translation_sse
from holon_coherence.providers.anthropic import AnthropicProvider
from holon_coherence.providers.gemini import GeminiProvider
from holon_coherence.providers.openai import OpenAIProvider
from holon_coherence.proxy.steps import record_metrics, wire_record
from holon_coherence.rag_indexer import RAGCodebaseIndexer


def _raise_runtime_error(*_args: Any, **_kwargs: Any) -> NoReturn:
    raise RuntimeError("unexpected")


def _assert_propagates(monkeypatch: pytest.MonkeyPatch, target: object, name: str, call: Callable[[], object]) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(target, name, _raise_runtime_error)
        with pytest.raises(RuntimeError):
            call()


def _circular_payload() -> dict[str, Any]:
    payload: dict[str, Any] = {}
    payload["self"] = payload
    return payload


def test_certifi_missing_logs_and_falls_back_to_system_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    bundle = tmp_path / "system-ca.pem"
    bundle.write_text("cert", encoding="utf-8")
    for env_var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(env_var, raising=False)
    monkeypatch.setattr(ca.ssl, "get_default_verify_paths", lambda: SimpleNamespace(cafile=None))
    monkeypatch.setitem(sys.modules, "certifi", None)
    monkeypatch.setattr(ca, "SYSTEM_CA_BUNDLE_CANDIDATE_PATHS", (str(tmp_path / "missing.pem"), str(bundle)))

    with caplog.at_level(logging.DEBUG, logger=ca.logger.name):
        assert ca.find_system_ca_bundle() == str(bundle)

    assert any("certifi" in record.getMessage() for record in caplog.records)


def test_load_default_providers_registers_builtin_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "_REGISTRY", {})

    registry._load_default_providers()

    assert isinstance(registry._REGISTRY["anthropic"], AnthropicProvider)
    assert isinstance(registry._REGISTRY["gemini"], GeminiProvider)
    assert isinstance(registry._REGISTRY[registry.DEFAULT_FALLBACK_PROVIDER_NAME], OpenAIProvider)


JSON_LOADS_SITES: list[tuple[str, Callable[[], Any], Any]] = [
    (
        "hybrid_cache._parse_normalized",
        lambda: HybridCacheStore._parse_normalized("not json", {"api_key": "secret", "q": "hi"}),
        scrub_sensitive_data({"api_key": "secret", "q": "hi"}),
    ),
    ("translation._parse_func_args", lambda: translation_response._parse_func_args("not json"), {"raw": "not json"}),
    ("record_metrics._best_effort_json", lambda: record_metrics._best_effort_json("not json"), "not json"),
]
JSON_LOADS_IDS = [site_id for site_id, _, _ in JSON_LOADS_SITES]


@pytest.mark.parametrize(
    ("call", "expected"),
    [(call, expected) for _, call, expected in JSON_LOADS_SITES],
    ids=JSON_LOADS_IDS,
)
def test_json_loads_sites_fall_back_on_invalid_json(call: Callable[[], Any], expected: Any) -> None:
    assert call() == expected


@pytest.mark.parametrize("call", [call for _, call, _ in JSON_LOADS_SITES], ids=JSON_LOADS_IDS)
def test_json_loads_sites_propagate_unexpected_errors(monkeypatch: pytest.MonkeyPatch, call: Callable[[], Any]) -> None:
    _assert_propagates(monkeypatch, json, "loads", call)


def test_sse_payload_parse_skips_invalid_json_and_propagates_unexpected_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_lines: list[str] = []
    translation_sse._process_single_sse_payload("not json", None, output_lines)
    assert output_lines == []

    _assert_propagates(
        monkeypatch, json, "loads", lambda: translation_sse._process_single_sse_payload("{}", None, output_lines)
    )


def test_json_dumps_sites_fall_back_on_circular_payloads() -> None:
    circular = _circular_payload()

    assert payload_cleaner._serialized_length(circular) is None
    delta = wire_record._delta(circular, circular, None)
    assert delta["raw_chars"] == 0
    assert delta["cleaned_chars"] == 0
    assert delta["chars_saved"] == 0


def test_normalize_payload_falls_back_on_unsortable_keys(tmp_path: Path) -> None:
    store = HybridCacheStore(cache_dir=str(tmp_path))
    payload: dict[Any, Any] = {1: "one", "two": 2}

    assert store.normalize_payload(payload) == str(scrub_sensitive_data(payload))


def test_json_dumps_sites_propagate_unexpected_errors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = HybridCacheStore(cache_dir=str(tmp_path))

    _assert_propagates(monkeypatch, json, "dumps", lambda: payload_cleaner._serialized_length({"a": 1}))
    _assert_propagates(monkeypatch, json, "dumps", lambda: wire_record._delta({"a": 1}, {"a": 1}, None))
    _assert_propagates(monkeypatch, json, "dumps", lambda: store.normalize_payload({"a": 1}))


def _write_transactions(tmp_path: Path) -> Path:
    log_path = tmp_path / "transactions.jsonl"
    log_path.write_text('not json\n{"status_code": 200}\n', encoding="utf-8")
    return log_path


def test_transaction_log_skips_invalid_lines(tmp_path: Path) -> None:
    log_path = _write_transactions(tmp_path)
    state = aggregation.OfflineMetricsAccumulator()

    aggregation._accumulate_transaction_log(str(log_path), state)

    assert state.total_requests == 1


def test_transaction_log_propagates_unexpected_errors_to_reader_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_path = _write_transactions(tmp_path)

    _assert_propagates(
        monkeypatch,
        json,
        "loads",
        lambda: aggregation._accumulate_transaction_log(str(log_path), aggregation.OfflineMetricsAccumulator()),
    )
    with monkeypatch.context() as patch:
        patch.setattr(json, "loads", _raise_runtime_error)
        result = aggregation.read_offline_metrics(str(tmp_path))
    assert result is None


@pytest.mark.parametrize("error", [OSError("down"), urllib.error.URLError("down")], ids=["oserror", "urlerror"])
def test_http_probes_return_fallback_on_network_errors(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def _raise_network_error(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", _raise_network_error)

    assert metrics_command._query_live_proxy_metrics(1) is None
    assert ab_test.set_proxy_mode("baseline", port=1) is False


def test_http_probes_propagate_unexpected_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _assert_propagates(monkeypatch, urllib.request, "urlopen", lambda: metrics_command._query_live_proxy_metrics(1))
    _assert_propagates(monkeypatch, urllib.request, "urlopen", lambda: ab_test.set_proxy_mode("baseline", port=1))


def test_rag_indexer_skips_invalid_python_and_propagates_unexpected_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    indexer = RAGCodebaseIndexer(str(tmp_path))

    indexer._extract_ast_symbols("broken.py", "def broken(:\n")
    assert indexer.symbol_map == {}

    _assert_propagates(
        monkeypatch, ast, "parse", lambda: indexer._extract_ast_symbols("ok.py", "def ok():\n    return 1\n")
    )
