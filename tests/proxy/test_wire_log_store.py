from __future__ import annotations

import ast
import json
import logging
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.proxy import wire_log_store
from holon_coherence.proxy.wire_log_store import (
    MAX_TRANSACTIONS_JSONL_BYTES,
    MAX_TURN_FILES,
    persist_transaction,
)

STORE_LOGGER = "holon_coherence.proxy.wire_log_store"
BASE_MTIME_NS = 1_700_000_000_000_000_000
ONE_SECOND_NS = 1_000_000_000


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _turn_file_names(wire_dir: Path) -> set[str]:
    return {p.name for p in wire_dir.iterdir() if p.name.startswith("turn_") and p.name.endswith(".json")}


def _seed_turn_files(wire_dir: Path, count: int, first_mtime_ns: int = BASE_MTIME_NS) -> list[str]:
    wire_dir.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for idx in range(count):
        path = wire_dir / f"turn_{idx:04d}_seed.json"
        path.write_text("{}", encoding="utf-8")
        mtime_ns = first_mtime_ns + idx * ONE_SECOND_NS
        os.utime(path, ns=(mtime_ns, mtime_ns))
        names.append(path.name)
    return names


def _jsonl_line(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8")


def _seed_jsonl_so_next_append_reaches(wire_dir: Path, record: dict[str, Any], final_size: int) -> bytes:
    wire_dir.mkdir(parents=True, exist_ok=True)
    seed = b"x" * (final_size - len(_jsonl_line(record)) - 1) + b"\n"
    (wire_dir / "transactions.jsonl").write_bytes(seed)
    return seed


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and r.name == STORE_LOGGER]


def test_retention_limits_are_the_fixed_module_constants() -> None:
    assert MAX_TURN_FILES == 500
    assert MAX_TRANSACTIONS_JSONL_BYTES == 5 * 1024 * 1024 == 5_242_880


def test_owner_only_modes_come_from_file_modes() -> None:
    tree = ast.parse(Path(wire_log_store.__file__).read_text(encoding="utf-8"))
    imported_names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "holon_coherence.file_modes"
        for alias in node.names
    }
    assert {"OWNER_ONLY_DIR_MODE", "OWNER_ONLY_FILE_MODE"} <= imported_names


def test_store_never_reads_limits_from_environment_or_settings() -> None:
    tree = ast.parse(Path(wire_log_store.__file__).read_text(encoding="utf-8"))
    imported_modules = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    attribute_names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert imported_modules == {"__future__", "typing", "holon_coherence.file_modes", "holon_coherence.wire_log_files"}
    assert attribute_names.isdisjoint({"environ", "getenv", "environb", "putenv"})


def test_persist_writes_turn_file_and_jsonl_line_with_owner_only_modes(tmp_path: Path) -> None:
    wire_dir = tmp_path / "wire"
    record = {
        "turn_id": "turn/7 a",
        "flow_id": "flow:9",
        "captured_at": datetime(2026, 12, 1, tzinfo=UTC),
        "request": {"url": "https://api.example.test/v1/messages", "note": "naïve café ✓"},
    }

    persist_transaction(record, str(wire_dir))

    turn_file = wire_dir / "turn_turn_7_a_flow_9.json"
    jsonl_file = wire_dir / "transactions.jsonl"
    assert turn_file.read_text(encoding="utf-8") == json.dumps(record, indent=2, ensure_ascii=False, default=str)
    assert jsonl_file.read_bytes() == _jsonl_line(record)
    assert _mode(wire_dir) == 0o700
    assert _mode(turn_file) == 0o600
    assert _mode(jsonl_file) == 0o600
    assert sorted(p.name for p in wire_dir.iterdir()) == ["transactions.jsonl", "turn_turn_7_a_flow_9.json"]


def test_persist_defaults_missing_ids_and_appends_one_line_per_call(tmp_path: Path) -> None:
    persist_transaction({"status": 200}, str(tmp_path))
    persist_transaction({"turn_id": 2, "flow_id": "b"}, str(tmp_path))

    assert _turn_file_names(tmp_path) == {"turn_0_flow.json", "turn_2_b.json"}
    lines = (tmp_path / "transactions.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [{"status": 200}, {"turn_id": 2, "flow_id": "b"}]


def test_prune_removes_oldest_turn_files_beyond_limit(tmp_path: Path) -> None:
    seeded = _seed_turn_files(tmp_path, 600)

    persist_transaction({"turn_id": "new", "flow_id": "flow"}, str(tmp_path))

    survivors = _turn_file_names(tmp_path)
    assert len(survivors) == MAX_TURN_FILES
    assert survivors == {*seeded[-(MAX_TURN_FILES - 1) :], "turn_new_flow.json"}


def test_prune_keeps_everything_at_exactly_the_limit(tmp_path: Path) -> None:
    seeded = _seed_turn_files(tmp_path, MAX_TURN_FILES - 1)

    persist_transaction({"turn_id": "new", "flow_id": "flow"}, str(tmp_path))

    assert _turn_file_names(tmp_path) == {*seeded, "turn_new_flow.json"}


def test_prune_removes_one_file_when_one_over_the_limit(tmp_path: Path) -> None:
    seeded = _seed_turn_files(tmp_path, MAX_TURN_FILES)

    persist_transaction({"turn_id": "new", "flow_id": "flow"}, str(tmp_path))

    assert _turn_file_names(tmp_path) == {*seeded[1:], "turn_new_flow.json"}


def test_prune_never_removes_the_turn_file_just_written(tmp_path: Path) -> None:
    one_day_ahead_ns = (int(datetime.now(UTC).timestamp()) + 86_400) * ONE_SECOND_NS
    seeded = _seed_turn_files(tmp_path, MAX_TURN_FILES, first_mtime_ns=one_day_ahead_ns)

    persist_transaction({"turn_id": "new", "flow_id": "flow"}, str(tmp_path))

    assert _turn_file_names(tmp_path) == {*seeded[1:], "turn_new_flow.json"}


def test_prune_leaves_files_that_are_not_turn_files(tmp_path: Path) -> None:
    _seed_turn_files(tmp_path, MAX_TURN_FILES + 5)
    bystanders = ["notes.json", "turn_1_flow.json.abc123.tmp", "turns.txt", "transactions.jsonl.1"]
    for name in bystanders:
        path = tmp_path / name
        path.write_text("keep", encoding="utf-8")
        os.utime(path, ns=(1, 1))
    turn_named_dir = tmp_path / "turn_archive.json"
    turn_named_dir.mkdir()
    nested_turn_file = tmp_path / "nested" / "turn_0_old.json"
    nested_turn_file.parent.mkdir()
    nested_turn_file.write_text("{}", encoding="utf-8")
    os.utime(nested_turn_file, ns=(1, 1))

    persist_transaction({"turn_id": "new", "flow_id": "flow"}, str(tmp_path))

    for name in bystanders:
        assert (tmp_path / name).read_text(encoding="utf-8") == "keep"
    assert turn_named_dir.is_dir()
    assert nested_turn_file.is_file()
    assert len(_turn_file_names(tmp_path) - {"turn_archive.json"}) == MAX_TURN_FILES


def test_jsonl_is_not_rotated_at_exactly_the_byte_limit(tmp_path: Path) -> None:
    record = {"turn_id": 1, "flow_id": "edge"}
    seed = _seed_jsonl_so_next_append_reaches(tmp_path, record, MAX_TRANSACTIONS_JSONL_BYTES)

    persist_transaction(record, str(tmp_path))

    jsonl_file = tmp_path / "transactions.jsonl"
    assert jsonl_file.stat().st_size == MAX_TRANSACTIONS_JSONL_BYTES
    assert jsonl_file.read_bytes() == seed + _jsonl_line(record)
    assert not (tmp_path / "transactions.jsonl.1").exists()


def test_jsonl_rotates_to_backup_one_byte_past_the_limit(tmp_path: Path) -> None:
    record = {"turn_id": 1, "flow_id": "edge"}
    seed = _seed_jsonl_so_next_append_reaches(tmp_path, record, MAX_TRANSACTIONS_JSONL_BYTES + 1)

    persist_transaction(record, str(tmp_path))

    backup = tmp_path / "transactions.jsonl.1"
    assert not (tmp_path / "transactions.jsonl").exists()
    assert backup.read_bytes() == seed + _jsonl_line(record)
    assert backup.stat().st_size == MAX_TRANSACTIONS_JSONL_BYTES + 1
    assert _mode(backup) == 0o600

    follow_up = {"turn_id": 2, "flow_id": "fresh"}
    persist_transaction(follow_up, str(tmp_path))

    assert (tmp_path / "transactions.jsonl").read_bytes() == _jsonl_line(follow_up)
    assert _mode(tmp_path / "transactions.jsonl") == 0o600
    assert backup.read_bytes() == seed + _jsonl_line(record)


def test_second_rotation_replaces_the_single_backup(tmp_path: Path) -> None:
    first = {"turn_id": 1, "flow_id": "first_generation"}
    second = {"turn_id": 2, "flow_id": "second_generation"}

    _seed_jsonl_so_next_append_reaches(tmp_path, first, MAX_TRANSACTIONS_JSONL_BYTES + 1)
    persist_transaction(first, str(tmp_path))
    second_seed = _seed_jsonl_so_next_append_reaches(tmp_path, second, MAX_TRANSACTIONS_JSONL_BYTES + 1)
    persist_transaction(second, str(tmp_path))

    log_names = sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("transactions"))
    assert log_names == ["transactions.jsonl.1"]
    backup_bytes = (tmp_path / "transactions.jsonl.1").read_bytes()
    assert backup_bytes == second_seed + _jsonl_line(second)
    assert b"first_generation" not in backup_bytes


def test_write_failure_is_logged_and_swallowed(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    blocking_file = tmp_path / "not_a_directory"
    blocking_file.write_text("", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        persist_transaction({"turn_id": 1}, str(blocking_file / "wire"))

    assert any("Failed to persist wire log transaction" in message for message in _warnings(caplog))
    assert blocking_file.read_text(encoding="utf-8") == ""


def test_failed_turn_file_write_leaves_no_partial_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def failing_dump(*args: Any, **kwargs: Any) -> None:
        raise ValueError("unserialisable record")

    monkeypatch.setattr(json, "dump", failing_dump)
    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        persist_transaction({"turn_id": 1, "flow_id": "broken"}, str(tmp_path))

    assert list(tmp_path.iterdir()) == []
    assert any("unserialisable record" in message for message in _warnings(caplog))


def test_prune_failure_is_logged_and_swallowed_and_rotation_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    record = {"turn_id": "new", "flow_id": "flow"}
    _seed_turn_files(tmp_path, MAX_TURN_FILES + 10)
    _seed_jsonl_so_next_append_reaches(tmp_path, record, MAX_TRANSACTIONS_JSONL_BYTES + 1)

    def denied_unlink(path: str, *args: Any, **kwargs: Any) -> None:
        raise PermissionError(f"unlink denied: {path}")

    monkeypatch.setattr(os, "unlink", denied_unlink)
    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        persist_transaction(record, str(tmp_path))
    monkeypatch.undo()

    assert any("Failed to prune wire log turn files" in message for message in _warnings(caplog))
    assert (tmp_path / "turn_new_flow.json").is_file()
    assert len(_turn_file_names(tmp_path)) == MAX_TURN_FILES + 11
    assert (tmp_path / "transactions.jsonl.1").read_bytes().endswith(_jsonl_line(record))
    assert not (tmp_path / "transactions.jsonl").exists()


def test_rotation_failure_is_logged_and_swallowed_and_pruning_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    record = {"turn_id": "new", "flow_id": "flow"}
    _seed_turn_files(tmp_path, MAX_TURN_FILES + 10)
    seed = _seed_jsonl_so_next_append_reaches(tmp_path, record, MAX_TRANSACTIONS_JSONL_BYTES + 1)
    real_replace = os.replace

    def replace_refusing_backup(src: str, dst: str, *args: Any, **kwargs: Any) -> None:
        if str(dst).endswith("transactions.jsonl.1"):
            raise PermissionError("rotation denied")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace_refusing_backup)
    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        persist_transaction(record, str(tmp_path))
    monkeypatch.undo()

    assert any("Failed to rotate wire log transactions.jsonl" in message for message in _warnings(caplog))
    assert (tmp_path / "transactions.jsonl").read_bytes() == seed + _jsonl_line(record)
    assert not (tmp_path / "transactions.jsonl.1").exists()
    assert len(_turn_file_names(tmp_path)) == MAX_TURN_FILES


def test_unexpected_retention_error_is_swallowed_by_the_persistence_handler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def exploding_rotation(wire_log_dir: str) -> None:
        raise RuntimeError("unexpected retention bug")

    monkeypatch.setattr(wire_log_store, "_rotate_transactions_jsonl", exploding_rotation)
    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        persist_transaction({"turn_id": 1, "flow_id": "kept"}, str(tmp_path))

    assert any("unexpected retention bug" in message for message in _warnings(caplog))
    assert (tmp_path / "turn_1_kept.json").is_file()
    assert (tmp_path / "transactions.jsonl").read_bytes() == _jsonl_line({"turn_id": 1, "flow_id": "kept"})


def _failing_dump(exc: Exception) -> Any:
    def dump(*_args: object, **_kwargs: object) -> None:
        raise exc

    return dump


@pytest.mark.parametrize("exc", [TypeError("keys must be str"), OSError("disk full"), ValueError("circular")])
def test_failed_turn_write_reraises_and_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    monkeypatch.setattr(json, "dump", _failing_dump(exc))
    with pytest.raises(type(exc)):
        wire_log_store._write_turn_file({"turn_id": 1}, str(tmp_path / "turn_1.json"))
    assert list(tmp_path.iterdir()) == []


def test_unexpected_turn_write_error_propagates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(json, "dump", _failing_dump(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        wire_log_store._write_turn_file({"turn_id": 1}, str(tmp_path / "turn_1.json"))
