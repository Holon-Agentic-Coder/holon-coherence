from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from holon_coherence.metrics_math import DEFAULT_WIRE_LOG_DIR
from holon_coherence.proxy import wire_log
from holon_coherence.proxy.wire_log import (
    WIRE_LOG_MAX_PENDING,
    _pending_wire_log_futures,
    _wire_log_lock,
    dump_wire_transaction,
    flush_wire_logs,
    get_dropped_wire_log_count,
    is_flow_passive,
    is_passive_monitoring,
    is_wire_logging_enabled,
    log_telemetry,
)
from holon_coherence.proxy.wire_log_store import MAX_TRANSACTIONS_JSONL_BYTES, MAX_TURN_FILES


def test_is_wire_logging_enabled(monkeypatch) -> None:
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    assert is_wire_logging_enabled() is True
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "0")
    assert is_wire_logging_enabled() is False


def test_is_passive_monitoring(monkeypatch) -> None:
    monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "1")
    assert is_passive_monitoring() is True
    monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "0")
    monkeypatch.setenv("COHERENCE_TOKEN_REDUCTION", "1")
    assert is_passive_monitoring() is False


def test_is_flow_passive_header_override() -> None:
    flow = SimpleNamespace(request=SimpleNamespace(headers={"x-holon-passive": "1"}))
    assert is_flow_passive(flow) is True

    flow.request.headers = {"x-holon-passive": "0"}
    assert is_flow_passive(flow) is False


def test_dump_wire_transaction_and_flush(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    wire_dir = str(tmp_path / "wire_logs")

    record = {
        "turn_id": 42,
        "flow_id": "test_flow_123",
        "agent_id": "agy",
        "content": "test payload",
    }

    dump_wire_transaction(record, wire_log_dir=wire_dir)
    flush_wire_logs(timeout=5.0)

    turn_file = Path(wire_dir) / "turn_42_test_flow_123.json"
    assert turn_file.exists()
    loaded = json.loads(turn_file.read_text(encoding="utf-8"))
    assert loaded["turn_id"] == 42
    assert loaded["flow_id"] == "test_flow_123"

    jsonl_file = Path(wire_dir) / "transactions.jsonl"
    assert jsonl_file.exists()
    lines = jsonl_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["turn_id"] == 42


def test_log_telemetry_stdout(capsys) -> None:
    log_telemetry("telemetry testing message")


def test_dump_wire_transaction_prunes_completed_futures_on_submission(tmp_path: Path, monkeypatch) -> None:
    get_dropped_wire_log_count(reset=True)
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    monkeypatch.setenv("WIRE_LOG_MAX_PENDING", "1")

    done_future: concurrent.futures.Future[None] = concurrent.futures.Future()
    done_future.set_result(None)
    with _wire_log_lock:
        _pending_wire_log_futures.add(done_future)

    try:
        dump_wire_transaction({"turn_id": 1, "flow_id": "prune"}, wire_log_dir=str(tmp_path))
        with _wire_log_lock:
            assert done_future not in _pending_wire_log_futures
        assert get_dropped_wire_log_count() == 0
        flush_wire_logs(timeout=5.0)
        assert (tmp_path / "turn_1_prune.json").exists()
    finally:
        with _wire_log_lock:
            _pending_wire_log_futures.discard(done_future)
        flush_wire_logs(timeout=5.0)
        get_dropped_wire_log_count(reset=True)


def test_dump_wire_transaction_bounds_pending_queue_and_counts_drops(tmp_path: Path, monkeypatch) -> None:
    get_dropped_wire_log_count(reset=True)
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    monkeypatch.setenv("WIRE_LOG_MAX_PENDING", "2")

    placeholders: list[concurrent.futures.Future[None]] = [
        concurrent.futures.Future(),
        concurrent.futures.Future(),
    ]
    with _wire_log_lock:
        _pending_wire_log_futures.update(placeholders)

    try:
        overflow_futures = [
            dump_wire_transaction({"turn_id": idx, "flow_id": "overflow"}, wire_log_dir=str(tmp_path))
            for idx in range(3)
        ]
        for future in overflow_futures:
            assert future.done() is True
            assert future.result(timeout=1.0) is None
        with _wire_log_lock:
            assert len(_pending_wire_log_futures) == 2
        assert get_dropped_wire_log_count() == 3
        assert get_dropped_wire_log_count(reset=True) == 3
        assert get_dropped_wire_log_count() == 0
    finally:
        with _wire_log_lock:
            _pending_wire_log_futures.difference_update(placeholders)
        get_dropped_wire_log_count(reset=True)


def test_wire_log_max_pending_invalid_env_falls_back_to_default(tmp_path: Path, monkeypatch) -> None:
    assert WIRE_LOG_MAX_PENDING == 256
    get_dropped_wire_log_count(reset=True)
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")

    try:
        for raw_value in ("invalid", "-5"):
            monkeypatch.setenv("WIRE_LOG_MAX_PENDING", raw_value)
            dump_wire_transaction({"turn_id": 1, "flow_id": f"fallback_{raw_value}"}, wire_log_dir=str(tmp_path))
            flush_wire_logs(timeout=5.0)
            assert get_dropped_wire_log_count() == 0
            assert (tmp_path / f"turn_1_fallback_{raw_value}.json").exists()
    finally:
        flush_wire_logs(timeout=5.0)
        get_dropped_wire_log_count(reset=True)


class _RaisingHeaders:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def get(self, *_args: object, **_kwargs: object) -> str:
        raise self.error


def _raise_runtime_error(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError("ctx log unavailable")


def test_is_flow_passive_logs_debug_on_header_error(caplog: pytest.LogCaptureFixture) -> None:
    headers = _RaisingHeaders(TypeError("bad header lookup"))
    flow = SimpleNamespace(request=SimpleNamespace(headers=headers))
    with caplog.at_level(logging.DEBUG, logger="holon_coherence.proxy.wire_log"):
        assert is_flow_passive(flow, default_passive=True) is True
    assert any(r.levelno == logging.DEBUG and "bad header lookup" in r.getMessage() for r in caplog.records)

    caplog.clear()
    headers.error = AttributeError("missing header method")
    with caplog.at_level(logging.DEBUG, logger="holon_coherence.proxy.wire_log"):
        assert is_flow_passive(flow, default_passive=False) is False
    assert any(r.levelno == logging.DEBUG and "missing header method" in r.getMessage() for r in caplog.records)


def test_log_telemetry_logs_debug_and_falls_back_on_ctx_runtime_error(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ctx = SimpleNamespace(log=SimpleNamespace(info=_raise_runtime_error))
    monkeypatch.setattr("holon_coherence.proxy.wire_log.ctx", fake_ctx)
    monkeypatch.setitem(sys.modules, "holon_coherence.mitm_addon", None)
    with caplog.at_level(logging.DEBUG, logger="holon_coherence.proxy.wire_log"):
        log_telemetry("telemetry fallback message")

    assert any(r.levelno == logging.DEBUG and "ctx log unavailable" in r.getMessage() for r in caplog.records)
    assert any(r.levelno == logging.INFO and "telemetry fallback message" in r.getMessage() for r in caplog.records)


def test_wire_log_env_resolution_is_dynamic_without_import_freeze(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = dict(os.environ)
    env["WIRE_LOG_DIR"] = str(tmp_path / "env_before_import")
    code = "import holon_coherence.proxy.wire_log as w; print(w.WIRE_LOG_DIR)"
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == DEFAULT_WIRE_LOG_DIR

    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "false")
    assert is_wire_logging_enabled() is False
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "true")
    assert is_wire_logging_enabled() is True

    monkeypatch.setenv("HOLON_PASSIVE_MONITORING", "0")
    monkeypatch.setenv("COHERENCE_TOKEN_REDUCTION", "0")
    assert is_passive_monitoring() is True
    monkeypatch.setenv("COHERENCE_TOKEN_REDUCTION", "1")
    assert is_passive_monitoring() is False

    dir_a = tmp_path / "dyn_a"
    dir_b = tmp_path / "dyn_b"
    monkeypatch.setenv("WIRE_LOG_MAX_PENDING", "0")
    get_dropped_wire_log_count(reset=True)
    monkeypatch.setenv("WIRE_LOG_DIR", str(dir_a))
    dump_wire_transaction({"turn_id": 1, "flow_id": "dropped"}).result(timeout=5)
    assert get_dropped_wire_log_count(reset=True) == 1
    assert not dir_a.exists()

    monkeypatch.setenv("WIRE_LOG_MAX_PENDING", "4")
    monkeypatch.setenv("WIRE_LOG_DIR", str(dir_b))
    dump_wire_transaction({"turn_id": 2, "flow_id": "written"}).result(timeout=5)
    flush_wire_logs(timeout=5.0)
    assert (dir_b / "turn_2_written.json").is_file()


def test_write_transaction_sync_delegates_to_the_wire_log_store(tmp_path: Path, monkeypatch) -> None:
    delegated_calls: list[tuple[dict[str, object], str]] = []
    monkeypatch.setattr(
        wire_log, "persist_transaction", lambda record, wire_dir: delegated_calls.append((record, wire_dir))
    )
    record = {"turn_id": 1, "flow_id": "delegated"}

    assert cast(object, wire_log._write_transaction_sync(record, str(tmp_path))) is None

    assert delegated_calls == [(record, str(tmp_path))]
    assert list(tmp_path.iterdir()) == []


def test_dump_wire_transaction_keeps_wire_log_directory_bounded(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ENABLE_WIRE_LOGGING", "1")
    for idx in range(MAX_TURN_FILES + 20):
        seeded = tmp_path / f"turn_{idx:04d}_seed.json"
        seeded.write_text("{}", encoding="utf-8")
        os.utime(seeded, ns=(1_700_000_000_000_000_000 + idx, 1_700_000_000_000_000_000 + idx))
    (tmp_path / "transactions.jsonl").write_bytes(b"x" * MAX_TRANSACTIONS_JSONL_BYTES + b"\n")

    dump_wire_transaction({"turn_id": 7, "flow_id": "bounded"}, wire_log_dir=str(tmp_path)).result(timeout=5.0)
    flush_wire_logs(timeout=5.0)

    turn_files = sorted(p.name for p in tmp_path.glob("turn_*.json"))
    assert len(turn_files) == MAX_TURN_FILES
    assert "turn_7_bounded.json" in turn_files
    assert turn_files[0] == "turn_0021_seed.json"
    assert not (tmp_path / "transactions.jsonl").exists()
    assert (tmp_path / "transactions.jsonl.1").read_bytes().endswith(b'{"turn_id": 7, "flow_id": "bounded"}\n')


def _executor_whose_shutdown_raises(exc: Exception) -> SimpleNamespace:
    def shutdown(wait: bool = True) -> None:
        raise exc

    return SimpleNamespace(shutdown=shutdown)


def test_shutdown_wire_logs_clears_executor_when_shutdown_races(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire_log, "_wire_log_executor", _executor_whose_shutdown_raises(RuntimeError("race")))
    wire_log.shutdown_wire_logs()
    assert wire_log._wire_log_executor is None


def test_shutdown_wire_logs_propagates_unexpected_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire_log, "_wire_log_executor", _executor_whose_shutdown_raises(ValueError("bug")))
    with pytest.raises(ValueError):
        wire_log.shutdown_wire_logs()
