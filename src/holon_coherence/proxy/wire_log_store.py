from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import uuid
from typing import Any

__all__ = [
    "MAX_TRANSACTIONS_JSONL_BYTES",
    "MAX_TURN_FILES",
    "TRANSACTIONS_JSONL_BACKUP_FILENAME",
    "TRANSACTIONS_JSONL_FILENAME",
    "write_transaction",
]

logger = logging.getLogger(__name__)

MAX_TURN_FILES = 500
MAX_TRANSACTIONS_JSONL_BYTES = 256 * 1024 * 1024
TRANSACTIONS_JSONL_FILENAME = "transactions.jsonl"
TRANSACTIONS_JSONL_BACKUP_FILENAME = f"{TRANSACTIONS_JSONL_FILENAME}.1"
TURN_FILE_PREFIX = "turn_"
TURN_FILE_SUFFIX = ".json"
_UNSAFE_FILENAME_CHARS = re.compile(r"[^a-zA-Z0-9_\-]")


def _turn_file_path(record: dict[str, Any], wire_log_dir: str) -> str:
    safe_turn_id = _UNSAFE_FILENAME_CHARS.sub("_", str(record.get("turn_id", 0)))
    safe_flow_id = _UNSAFE_FILENAME_CHARS.sub("_", str(record.get("flow_id", "flow")))
    return os.path.join(wire_log_dir, f"{TURN_FILE_PREFIX}{safe_turn_id}_{safe_flow_id}{TURN_FILE_SUFFIX}")


def _write_turn_file(record: dict[str, Any], wire_log_dir: str) -> None:
    filepath = _turn_file_path(record, wire_log_dir)
    tmp_filepath = f"{filepath}.{uuid.uuid4().hex[:6]}.tmp"
    try:
        fd = os.open(tmp_filepath, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False, default=str)
        with contextlib.suppress(OSError):
            os.chmod(tmp_filepath, 0o600)
        os.replace(tmp_filepath, filepath)
        with contextlib.suppress(OSError):
            os.chmod(filepath, 0o600)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_filepath)
        raise


def _rotate_oversized_transactions_jsonl(wire_log_dir: str) -> None:
    jsonl_path = os.path.join(wire_log_dir, TRANSACTIONS_JSONL_FILENAME)
    backup_path = os.path.join(wire_log_dir, TRANSACTIONS_JSONL_BACKUP_FILENAME)
    try:
        size = os.path.getsize(jsonl_path)
        if size <= MAX_TRANSACTIONS_JSONL_BYTES:
            return
        os.replace(jsonl_path, backup_path)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        logger.warning("Failed to rotate wire log transactions file: %s", exc)
        return
    logger.warning(
        "Wire log transactions file exceeded %d bytes (%d bytes): moved %s to %s, replacing any earlier backup; "
        "offline metrics and ab-test read only %s, so records written before this point are no longer scored",
        MAX_TRANSACTIONS_JSONL_BYTES,
        size,
        jsonl_path,
        backup_path,
        TRANSACTIONS_JSONL_FILENAME,
    )


def _append_transaction(record: dict[str, Any], wire_log_dir: str) -> None:
    jsonl_path = os.path.join(wire_log_dir, TRANSACTIONS_JSONL_FILENAME)
    j_fd = os.open(jsonl_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(j_fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    with contextlib.suppress(OSError):
        os.chmod(jsonl_path, 0o600)


def _is_turn_file(entry: os.DirEntry[str]) -> bool:
    return (
        entry.name.startswith(TURN_FILE_PREFIX)
        and entry.name.endswith(TURN_FILE_SUFFIX)
        and entry.is_file(follow_symlinks=False)
    )


def _prune_oldest_turn_files(wire_log_dir: str) -> None:
    try:
        with os.scandir(wire_log_dir) as entries:
            turn_files = sorted(
                (entry.stat(follow_symlinks=False).st_mtime_ns, entry.name) for entry in entries if _is_turn_file(entry)
            )
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        logger.warning("Failed to prune wire log turn files: %s", exc)
        return
    failures: list[Exception] = []
    for _, name in turn_files[: max(0, len(turn_files) - MAX_TURN_FILES)]:
        try:
            os.unlink(os.path.join(wire_log_dir, name))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            failures.append(exc)
    if failures:
        logger.warning("Failed to prune %d wire log turn files; first error: %s", len(failures), failures[0])


def write_transaction(record: dict[str, Any], wire_log_dir: str) -> None:
    directory_ready = False
    try:
        os.makedirs(wire_log_dir, mode=0o700, exist_ok=True)
        directory_ready = True
        with contextlib.suppress(OSError):
            os.chmod(wire_log_dir, 0o700)
        _write_turn_file(record, wire_log_dir)
        _rotate_oversized_transactions_jsonl(wire_log_dir)
        _append_transaction(record, wire_log_dir)
    except Exception as exc:
        logger.warning("Failed to persist wire log transaction: %s", exc)
    if directory_ready:
        _prune_oldest_turn_files(wire_log_dir)
