from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from holon_coherence.ab_testing import evaluation
from holon_coherence.ab_testing.offline_replay import evaluate_offline_ab_run
from holon_coherence.ab_testing.paired_runs import evaluate_runs
from holon_coherence.ab_testing.parity import _check_structural_parity
from holon_coherence.ab_testing.trace_loading import load_trace_transactions, load_transactions_from_path
from holon_coherence.payload_cleaner import JSONContextCleaner


def test_load_trace_transactions_json_array(tmp_path: Path) -> None:
    fpath = tmp_path / "trace_array.json"
    records = [{"turn_id": "t1", "raw_request": {"request": {"messages": [{"role": "user", "content": "hello"}]}}}]
    fpath.write_text(json.dumps(records), encoding="utf-8")

    loaded = load_trace_transactions(str(fpath))
    assert len(loaded) == 1
    assert loaded[0]["turn_id"] == "t1"


def test_load_trace_transactions_jsonl_with_corrupt_lines(tmp_path: Path) -> None:
    fpath = tmp_path / "trace.jsonl"
    fpath.write_text(
        "   \n"
        '{"turn_id": "t1", "raw_request": {"request": {"messages": []}}}\n'
        "not json\n"
        '{"turn_id": "t2", "raw_request": {"request": {"messages": []}}}\n',
        encoding="utf-8",
    )
    loaded = load_trace_transactions(str(fpath))
    assert len(loaded) == 2
    assert loaded[0]["turn_id"] == "t1"
    assert loaded[1]["turn_id"] == "t2"


def test_load_trace_transactions_nonexistent() -> None:
    with pytest.raises(FileNotFoundError):
        load_trace_transactions("nonexistent_path_xyz.jsonl")


def test_load_trace_transactions_empty(tmp_path: Path) -> None:
    fpath = tmp_path / "empty.jsonl"
    fpath.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="No valid transaction records"):
        load_trace_transactions(str(fpath))


def test_load_transactions_from_path_dir_walk(tmp_path: Path) -> None:
    subdir = tmp_path / "traces"
    subdir.mkdir()
    (subdir / "run1.jsonl").write_text('{"turn_id": "t1"}\n', encoding="utf-8")
    (subdir / "turn_002.json").write_text('{"turn_id": "t2"}', encoding="utf-8")

    txs = load_transactions_from_path(str(subdir))
    turn_ids = {t["turn_id"] for t in txs}
    assert turn_ids == {"t1", "t2"}


def test_evaluate_offline_ab_run_parity_failure() -> None:
    tx = {
        "turn_id": "t-discrepancy",
        "provider": "anthropic",
        "raw_request": {
            "request": {
                "messages": [{"role": "user", "content": "hello"}],
            }
        },
        "response": {"usage": {"input_tokens": 100}},
    }

    class DummyCleaner:
        def process_payload_with_stats(self, payload: dict[str, Any], provider: str = "anthropic") -> SimpleNamespace:
            return SimpleNamespace(payload={"no_messages": True}, tool_outputs_omitted=0, cache_control_injected=0)

    scorecard = evaluate_offline_ab_run([tx], cleaner=cast(JSONContextCleaner, DummyCleaner()))
    assert scorecard.semantic_parity_verified is False


def test_evaluate_runs_different_turn_lengths() -> None:
    base_txs = [
        {
            "turn_id": "t1",
            "provider": "anthropic",
            "mode": "baseline",
            "raw_request": {"request": {"messages": [{"role": "user", "content": "hi"}]}},
            "response": {"status": 200, "usage": {"input_tokens": 1000}},
            "timing": {"ttft_ms": 100.0, "decode_tps": 50.0},
        },
        {
            "turn_id": "t2",
            "provider": "anthropic",
            "mode": "baseline",
            "raw_request": {"request": {"messages": [{"role": "user", "content": "hi 2"}]}},
            "response": {"status": 200, "usage": {"input_tokens": 1200}},
        },
    ]
    opt_txs = [
        {
            "turn_id": "t1",
            "provider": "anthropic",
            "mode": "optimized",
            "raw_request": {"request": {"messages": [{"role": "user", "content": "hi"}]}},
            "cleaned_request": {"request": {"messages": [{"role": "user", "content": "hi"}]}},
            "response": {"status": 200, "usage": {"input_tokens": 700}},
            "timing": {"ttft_ms": 80.0, "decode_tps": 60.0},
        }
    ]

    scorecard = evaluate_runs(base_txs, opt_txs, fail_under_reduction=20.0)
    assert scorecard.total_turns == 1
    assert scorecard.baseline_input_tokens == 1000
    assert scorecard.optimized_input_tokens == 700
    assert scorecard.tokens_reduced == 300
    assert scorecard.token_reduction_pct == 30.0
    assert scorecard.passed_threshold is True
    assert scorecard.baseline_ttft_ms == 100.0
    assert scorecard.optimized_ttft_ms == 80.0
    assert scorecard.ttft_delta_ms == 20.0
    table = scorecard.render_table()
    assert "Structural Parity Check" in table
    assert "100% Structural Equivalence" not in table


def test_check_structural_parity_symbol_and_behavior() -> None:
    assert hasattr(evaluation, "_check_structural_parity")
    assert not hasattr(evaluation, "_check_semantic_parity")

    orig = {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}]}
    same_role = {"messages": [{"role": "assistant", "content": "ok"}]}
    diff_role = {"messages": [{"role": "user", "content": "hi"}]}

    assert _check_structural_parity(orig, same_role) is True
    assert _check_structural_parity(orig, {"messages": []}) is False
    assert _check_structural_parity(orig, {}) is False
    assert _check_structural_parity(orig, diff_role) is False


def _write_turns(path: Path, turn_ids: list[str], prefix: str = "") -> None:
    path.write_text(prefix + "".join(json.dumps({"turn_id": t}) + "\n" for t in turn_ids), encoding="utf-8")


def _loaded_turn_ids(directory: Path) -> list[str]:
    return [tx["turn_id"] for tx in load_transactions_from_path(str(directory))]


def test_load_transactions_from_path_reads_rotated_backup_then_current(tmp_path: Path) -> None:
    _write_turns(tmp_path / "transactions.jsonl", ["t3", "t4"])
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1", "t2"])
    (tmp_path / "turn_t9_flow.json").write_text('{"turn_id": "t9"}', encoding="utf-8")

    assert _loaded_turn_ids(tmp_path) == ["t1", "t2", "t3", "t4"]


def test_load_transactions_from_path_reads_backup_when_current_is_absent(tmp_path: Path) -> None:
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1", "t2"])
    (tmp_path / "turn_t9_flow.json").write_text('{"turn_id": "t9"}', encoding="utf-8")

    assert _loaded_turn_ids(tmp_path) == ["t1", "t2"]


def test_load_transactions_from_path_tolerates_one_log_without_records(tmp_path: Path) -> None:
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1"])
    (tmp_path / "transactions.jsonl").write_text("", encoding="utf-8")
    assert _loaded_turn_ids(tmp_path) == ["t1"]

    (tmp_path / "transactions.jsonl.1").write_text("not json\n", encoding="utf-8")
    _write_turns(tmp_path / "transactions.jsonl", ["t2"])
    assert _loaded_turn_ids(tmp_path) == ["t2"]


def test_load_transactions_from_path_skips_unparseable_lines_in_backup_and_current(tmp_path: Path) -> None:
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1"], prefix="{truncated\n[1]\n")
    _write_turns(tmp_path / "transactions.jsonl", ["t2"], prefix="\nnot json\n")

    assert _loaded_turn_ids(tmp_path) == ["t1", "t2"]


def test_load_transactions_from_path_raises_as_before_when_no_log_yields_records(tmp_path: Path) -> None:
    current = tmp_path / "transactions.jsonl"
    current.write_text("not json\n", encoding="utf-8")
    (tmp_path / "turn_t9_flow.json").write_text('{"turn_id": "t9"}', encoding="utf-8")

    with pytest.raises(ValueError) as current_only:
        load_transactions_from_path(str(tmp_path))
    assert str(current_only.value) == f"No valid transaction records found in {current}"

    (tmp_path / "transactions.jsonl.1").write_text("", encoding="utf-8")
    with pytest.raises(ValueError) as backup_and_current:
        load_transactions_from_path(str(tmp_path))
    assert str(backup_and_current.value) == f"No valid transaction records found in {current}"

    current.unlink()
    with pytest.raises(ValueError) as backup_only:
        load_transactions_from_path(str(tmp_path))
    assert str(backup_only.value) == f"No valid transaction records found in {tmp_path / 'transactions.jsonl.1'}"


@pytest.mark.parametrize("corrupt_name", ["transactions.jsonl.1", "transactions.jsonl"])
def test_load_transactions_from_path_raises_for_undecodable_log_beside_valid_one(
    tmp_path: Path, corrupt_name: str
) -> None:
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1"])
    _write_turns(tmp_path / "transactions.jsonl", ["t2"])
    (tmp_path / corrupt_name).write_bytes(b'{"turn_id": "\xff\xfe"}\n')

    with pytest.raises(UnicodeDecodeError):
        load_transactions_from_path(str(tmp_path))


@pytest.mark.parametrize("corrupt_name", ["transactions.jsonl.1", "transactions.jsonl"])
def test_load_transactions_from_path_raises_for_malformed_json_array_log_beside_valid_one(
    tmp_path: Path, corrupt_name: str
) -> None:
    _write_turns(tmp_path / "transactions.jsonl.1", ["t1"])
    _write_turns(tmp_path / "transactions.jsonl", ["t2"])
    corrupt = tmp_path / corrupt_name
    corrupt.write_text('[{"turn_id": "t0"},', encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid JSON array") as malformed:
        load_transactions_from_path(str(tmp_path))
    assert str(corrupt) in str(malformed.value)
