from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.proxy import wire_log_store
from holon_coherence.proxy.wire_log_store import write_transaction

STORE_LOGGER = "holon_coherence.proxy.wire_log_store"
OLD_MTIME_SECONDS = 1_600_000_000


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def _seed_turn_file(directory: Path, name: str, age_rank: int) -> Path:
    path = directory / name
    path.write_text("{}", encoding="utf-8")
    mtime_ns = (OLD_MTIME_SECONDS + age_rank) * 1_000_000_000
    os.utime(path, ns=(mtime_ns, mtime_ns))
    return path


def _jsonl_lines(directory: Path) -> list[str]:
    return (directory / "transactions.jsonl").read_text(encoding="utf-8").splitlines()


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and r.name == STORE_LOGGER]


def test_retention_limits_are_fixed_constants() -> None:
    assert wire_log_store.MAX_TURN_FILES == 500
    assert wire_log_store.MAX_TRANSACTIONS_JSONL_BYTES == 256 * 1024 * 1024
    assert wire_log_store.TRANSACTIONS_JSONL_FILENAME == "transactions.jsonl"
    assert wire_log_store.TRANSACTIONS_JSONL_BACKUP_FILENAME == "transactions.jsonl.1"


def test_store_reads_no_environment_or_settings() -> None:
    source = Path(wire_log_store.__file__).read_text(encoding="utf-8")
    for forbidden in ("environ", "getenv", "settings"):
        assert forbidden not in source


def test_write_transaction_keeps_existing_contents_and_permissions(tmp_path: Path) -> None:
    wire_dir = tmp_path / "wire"
    record = {"turn_id": 7, "flow_id": "flow", "text": "héllo wörld ✓", "path": Path("/some/where")}

    assert write_transaction(record, str(wire_dir)) is None

    turn_file = wire_dir / "turn_7_flow.json"
    jsonl_file = wire_dir / "transactions.jsonl"
    assert _mode(wire_dir) == 0o700
    assert turn_file.read_text(encoding="utf-8") == json.dumps(record, indent=2, ensure_ascii=False, default=str)
    assert jsonl_file.read_text(encoding="utf-8") == json.dumps(record, ensure_ascii=False, default=str) + "\n"
    assert _mode(turn_file) == 0o600
    assert _mode(jsonl_file) == 0o600
    assert list(wire_dir.glob("*.tmp")) == []
    assert sorted(p.name for p in wire_dir.iterdir()) == ["transactions.jsonl", "turn_7_flow.json"]


def test_write_transaction_sanitises_and_defaults_file_name(tmp_path: Path) -> None:
    write_transaction({"turn_id": "a/b", "flow_id": "f:1"}, str(tmp_path))
    write_transaction({}, str(tmp_path))

    assert (tmp_path / "turn_a_b_f_1.json").is_file()
    assert (tmp_path / "turn_0_flow.json").is_file()
    assert len(_jsonl_lines(tmp_path)) == 2


def test_prune_removes_oldest_turn_files_beyond_fixed_retention_count(tmp_path: Path) -> None:
    for i in range(600):
        _seed_turn_file(tmp_path, f"turn_{i}_seed.json", i)

    write_transaction({"turn_id": "new", "flow_id": "write"}, str(tmp_path))

    remaining = {p.name for p in tmp_path.glob("turn_*.json")}
    expected = {f"turn_{i}_seed.json" for i in range(101, 600)} | {"turn_new_write.json"}
    assert len(remaining) == 500
    assert remaining == expected
    assert not any((tmp_path / f"turn_{i}_seed.json").exists() for i in range(101))


def test_prune_keeps_all_turn_files_at_or_below_retention_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wire_log_store, "MAX_TURN_FILES", 3)
    _seed_turn_file(tmp_path, "turn_1_seed.json", 1)
    _seed_turn_file(tmp_path, "turn_2_seed.json", 2)

    write_transaction({"turn_id": 3, "flow_id": "new"}, str(tmp_path))

    assert {p.name for p in tmp_path.glob("turn_*.json")} == {
        "turn_1_seed.json",
        "turn_2_seed.json",
        "turn_3_new.json",
    }


def test_prune_only_touches_regular_turn_files_in_the_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wire_log_store, "MAX_TURN_FILES", 1)
    wire_dir = tmp_path / "wire"
    wire_dir.mkdir()
    outside_target = tmp_path / "outside.json"
    outside_target.write_text("outside", encoding="utf-8")
    old_seed = _seed_turn_file(wire_dir, "turn_1_seed.json", 5)
    notes = _seed_turn_file(wire_dir, "notes.json", 1)
    temp_file = _seed_turn_file(wire_dir, "turn_9_x.json.abc123.tmp", 1)
    backup = _seed_turn_file(wire_dir, "transactions.jsonl.1", 1)
    sub_dir = wire_dir / "turn_dir.json"
    sub_dir.mkdir()
    nested = _seed_turn_file(sub_dir, "turn_nested_file.json", 1)
    link = wire_dir / "turn_link.json"
    link.symlink_to(outside_target)
    os.utime(link, ns=(0, 0), follow_symlinks=False)
    os.utime(sub_dir, ns=(0, 0))

    write_transaction({"turn_id": 2, "flow_id": "new"}, str(wire_dir))

    assert not old_seed.exists()
    assert (wire_dir / "turn_2_new.json").is_file()
    assert notes.is_file()
    assert temp_file.is_file()
    assert backup.read_text(encoding="utf-8") == "{}"
    assert sub_dir.is_dir()
    assert nested.is_file()
    assert link.is_symlink()
    assert outside_target.read_text(encoding="utf-8") == "outside"
    assert len(_jsonl_lines(wire_dir)) == 1


def test_rotation_moves_jsonl_past_fixed_byte_limit_to_single_backup(tmp_path: Path) -> None:
    oversized = wire_log_store.MAX_TRANSACTIONS_JSONL_BYTES + 1
    jsonl_file = tmp_path / "transactions.jsonl"
    jsonl_file.touch(mode=0o600)
    os.truncate(jsonl_file, oversized)
    record = {"turn_id": 1, "flow_id": "rotated"}

    write_transaction(record, str(tmp_path))

    backup = tmp_path / "transactions.jsonl.1"
    assert backup.stat().st_size == oversized
    assert _mode(backup) == 0o600
    assert _jsonl_lines(tmp_path) == [json.dumps(record)]
    assert _mode(jsonl_file) == 0o600
    assert not (tmp_path / "transactions.jsonl.2").exists()


def test_rotation_leaves_jsonl_at_exact_limit_in_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_transaction({"turn_id": 1, "flow_id": "first"}, str(tmp_path))
    jsonl_file = tmp_path / "transactions.jsonl"
    monkeypatch.setattr(wire_log_store, "MAX_TRANSACTIONS_JSONL_BYTES", jsonl_file.stat().st_size)

    write_transaction({"turn_id": 2, "flow_id": "second"}, str(tmp_path))

    assert not (tmp_path / "transactions.jsonl.1").exists()
    assert [json.loads(line)["turn_id"] for line in _jsonl_lines(tmp_path)] == [1, 2]


def test_rotation_replaces_previous_backup_and_never_keeps_a_second_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = [{"turn_id": i, "flow_id": "rot", "pad": "x" * 40} for i in range(5)]
    line_bytes = len((json.dumps(records[0]) + "\n").encode("utf-8"))
    monkeypatch.setattr(wire_log_store, "MAX_TRANSACTIONS_JSONL_BYTES", line_bytes)
    backup = tmp_path / "transactions.jsonl.1"
    backups_seen: list[list[int]] = []

    for record in records:
        write_transaction(record, str(tmp_path))
        assert json.loads(_jsonl_lines(tmp_path)[-1]) == record
        if backup.exists():
            backups_seen.append([json.loads(line)["turn_id"] for line in backup.read_text("utf-8").splitlines()])

    assert backups_seen == [[0, 1], [0, 1], [2, 3]]
    assert [json.loads(line)["turn_id"] for line in _jsonl_lines(tmp_path)] == [4]
    assert not (tmp_path / "transactions.jsonl.2").exists()
    assert sorted(p.name for p in tmp_path.glob("transactions.jsonl*")) == [
        "transactions.jsonl",
        "transactions.jsonl.1",
    ]


def test_each_successful_rotation_is_logged_once_at_warning_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    records = [{"turn_id": i, "flow_id": "rot", "pad": "x" * 40} for i in range(5)]
    line_bytes = len((json.dumps(records[0]) + "\n").encode("utf-8"))
    monkeypatch.setattr(wire_log_store, "MAX_TRANSACTIONS_JSONL_BYTES", line_bytes)
    jsonl_file = tmp_path / "transactions.jsonl"
    backup = tmp_path / "transactions.jsonl.1"
    warnings_after_each_write: list[int] = []

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        for record in records:
            write_transaction(record, str(tmp_path))
            warnings_after_each_write.append(len(_warnings(caplog)))

    messages = _warnings(caplog)
    assert warnings_after_each_write == [0, 0, 1, 1, 2]
    for message in messages:
        assert f"exceeded {line_bytes} bytes ({2 * line_bytes} bytes)" in message
        assert f"moved {jsonl_file} to {backup}" in message
        assert "read only transactions.jsonl," in message
        assert "Failed" not in message


def test_rotation_failure_is_logged_and_record_is_still_appended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(wire_log_store, "MAX_TRANSACTIONS_JSONL_BYTES", 8)
    blocking_dir = tmp_path / "transactions.jsonl.1"
    blocking_dir.mkdir()
    (blocking_dir / "occupant").write_text("stay", encoding="utf-8")
    jsonl_file = tmp_path / "transactions.jsonl"
    jsonl_file.write_text('{"turn_id": "oversized"}\n', encoding="utf-8")
    record = {"turn_id": 2, "flow_id": "after_failed_rotation"}

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        assert write_transaction(record, str(tmp_path)) is None

    messages = _warnings(caplog)
    assert len(messages) == 1
    assert "Failed to rotate wire log transactions file" in messages[0]
    lines = _jsonl_lines(tmp_path)
    assert len(lines) == 2
    assert json.loads(lines[-1]) == record
    assert (blocking_dir / "occupant").read_text(encoding="utf-8") == "stay"


def test_prune_failure_is_logged_once_and_later_stale_files_are_still_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(wire_log_store, "MAX_TURN_FILES", 1)
    refused_seeds = [_seed_turn_file(tmp_path, f"turn_{i}_refused.json", i) for i in (1, 2)]
    deletable_seed = _seed_turn_file(tmp_path, "turn_3_deletable.json", 3)
    real_unlink = os.unlink

    def refuse_marked_turn_files(path: Any, *args: Any, **kwargs: Any) -> None:
        if os.path.basename(os.fspath(path)).endswith("_refused.json"):
            raise PermissionError(13, "Permission denied", os.fspath(path))
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patched, caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        patched.setattr(os, "unlink", refuse_marked_turn_files)
        assert write_transaction({"turn_id": 4, "flow_id": "new"}, str(tmp_path)) is None

    prune_warnings = [message for message in _warnings(caplog) if "prune" in message]
    assert len(prune_warnings) == 1
    assert "2 wire log turn files" in prune_warnings[0]
    assert "turn_1_refused.json" in prune_warnings[0]
    assert all(seed.exists() for seed in refused_seeds)
    assert not deletable_seed.exists()
    assert (tmp_path / "turn_4_new.json").is_file()
    assert [json.loads(line)["turn_id"] for line in _jsonl_lines(tmp_path)] == [4]


def test_persist_failure_is_logged_and_retention_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(wire_log_store, "MAX_TURN_FILES", 1)
    (tmp_path / "transactions.jsonl").mkdir()
    old_seed = _seed_turn_file(tmp_path, "turn_1_seed.json", 1)

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        assert write_transaction({"turn_id": 2, "flow_id": "new"}, str(tmp_path)) is None

    assert any("Failed to persist wire log transaction" in message for message in _warnings(caplog))
    assert (tmp_path / "turn_2_new.json").is_file()
    assert not old_seed.exists()
    assert (tmp_path / "transactions.jsonl").is_dir()


def test_failed_turn_file_write_leaves_no_temporary_file(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    class Unprintable:
        def __str__(self) -> str:
            raise RuntimeError("cannot render value")

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        assert write_transaction({"turn_id": 1, "flow_id": "bad", "value": Unprintable()}, str(tmp_path)) is None

    assert list(tmp_path.iterdir()) == []
    persist_warnings = [m for m in _warnings(caplog) if "Failed to persist wire log transaction" in m]
    assert len(persist_warnings) == 1
    assert "cannot render value" in persist_warnings[0]


def test_unusable_directory_never_raises_and_warns_once_per_write(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    plain_file = tmp_path / "plain_file"
    plain_file.write_text("not a directory", encoding="utf-8")
    unusable_directories = [str(plain_file), str(plain_file / "sub"), str(tmp_path / "nul\x00byte")]

    with caplog.at_level(logging.WARNING, logger=STORE_LOGGER):
        for directory in unusable_directories:
            assert write_transaction({"turn_id": 1, "flow_id": "a"}, directory) is None

    messages = _warnings(caplog)
    assert len(messages) == len(unusable_directories)
    assert all("Failed to persist wire log transaction" in message for message in messages)
    assert not any("prune" in message for message in messages)
    assert plain_file.read_text(encoding="utf-8") == "not a directory"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["plain_file"]
