from __future__ import annotations

from pathlib import Path

from holon_coherence.wire_log_files import (
    TRANSACTIONS_BACKUP_FILENAME,
    TRANSACTIONS_FILENAME,
    TURN_FILE_PREFIX,
    TURN_FILE_SUFFIX,
    existing_transaction_log_paths,
)


def test_shared_filenames_match_the_on_disk_wire_log_layout() -> None:
    assert TRANSACTIONS_FILENAME == "transactions.jsonl"
    assert TRANSACTIONS_BACKUP_FILENAME == "transactions.jsonl.1"
    assert TURN_FILE_PREFIX == "turn_"
    assert TURN_FILE_SUFFIX == ".json"


def test_no_paths_for_missing_or_empty_directory(tmp_path: Path) -> None:
    assert existing_transaction_log_paths(str(tmp_path)) == []
    assert existing_transaction_log_paths(str(tmp_path / "absent")) == []


def test_only_current_log_is_returned_when_no_backup_exists(tmp_path: Path) -> None:
    current = tmp_path / TRANSACTIONS_FILENAME
    current.write_text("", encoding="utf-8")
    assert existing_transaction_log_paths(str(tmp_path)) == [str(current)]


def test_only_backup_is_returned_between_rotation_and_next_write(tmp_path: Path) -> None:
    backup = tmp_path / TRANSACTIONS_BACKUP_FILENAME
    backup.write_text("", encoding="utf-8")
    assert existing_transaction_log_paths(str(tmp_path)) == [str(backup)]


def test_backup_precedes_current_log(tmp_path: Path) -> None:
    current = tmp_path / TRANSACTIONS_FILENAME
    backup = tmp_path / TRANSACTIONS_BACKUP_FILENAME
    current.write_text("", encoding="utf-8")
    backup.write_text("", encoding="utf-8")
    assert existing_transaction_log_paths(str(tmp_path)) == [str(backup), str(current)]


def test_directories_named_like_logs_are_not_returned(tmp_path: Path) -> None:
    (tmp_path / TRANSACTIONS_FILENAME).mkdir()
    (tmp_path / TRANSACTIONS_BACKUP_FILENAME).mkdir()
    assert existing_transaction_log_paths(str(tmp_path)) == []


def test_lookup_leaves_the_directory_unchanged(tmp_path: Path) -> None:
    (tmp_path / TRANSACTIONS_FILENAME).write_text("{}\n", encoding="utf-8")
    (tmp_path / "turn_1_flow.json").write_text("{}", encoding="utf-8")
    before = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir())
    existing_transaction_log_paths(str(tmp_path))
    existing_transaction_log_paths(str(tmp_path / "absent"))
    after = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir())
    assert after == before
    assert not (tmp_path / "absent").exists()
