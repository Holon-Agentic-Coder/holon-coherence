from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import uuid
from typing import Any

from holon_coherence.file_modes import OWNER_ONLY_DIR_MODE, OWNER_ONLY_FILE_MODE
from holon_coherence.wire_log_files import (
    TRANSACTIONS_BACKUP_FILENAME,
    TRANSACTIONS_FILENAME,
    TURN_FILE_PREFIX,
    TURN_FILE_SUFFIX,
)

__all__ = [
    "MAX_TRANSACTIONS_JSONL_BYTES",
    "MAX_TURN_FILES",
    "persist_transaction",
]

logger = logging.getLogger(__name__)

MAX_TURN_FILES = 500
MAX_TRANSACTIONS_JSONL_BYTES = 5 * 1024 * 1024
UNSAFE_FILENAME_CHARS = re.compile(r"[^a-zA-Z0-9_\-]")


def _turn_filename(record: dict[str, Any]) -> str:
    safe_turn_id = UNSAFE_FILENAME_CHARS.sub("_", str(record.get("turn_id", 0)))
    safe_flow_id = UNSAFE_FILENAME_CHARS.sub("_", str(record.get("flow_id", "flow")))
    return f"{TURN_FILE_PREFIX}{safe_turn_id}_{safe_flow_id}{TURN_FILE_SUFFIX}"


def _write_turn_file(record: dict[str, Any], turn_path: str) -> None:
    tmp_path = f"{turn_path}.{uuid.uuid4().hex[:6]}.tmp"
    try:
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, OWNER_ONLY_FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False, default=str)
        with contextlib.suppress(OSError):
            os.chmod(tmp_path, OWNER_ONLY_FILE_MODE)
        os.replace(tmp_path, turn_path)
        with contextlib.suppress(OSError):
            os.chmod(turn_path, OWNER_ONLY_FILE_MODE)
    except (OSError, TypeError, ValueError):  # why: a failed write must not leave a temp file behind
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def _append_transaction_line(record: dict[str, Any], jsonl_path: str) -> None:
    fd = os.open(jsonl_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, OWNER_ONLY_FILE_MODE)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    with contextlib.suppress(OSError):
        os.chmod(jsonl_path, OWNER_ONLY_FILE_MODE)


def _is_turn_file(entry: os.DirEntry[str]) -> bool:
    return (
        entry.name.startswith(TURN_FILE_PREFIX)
        and entry.name.endswith(TURN_FILE_SUFFIX)
        and entry.is_file(follow_symlinks=False)
    )


def _oldest_first(path: str) -> tuple[int, str]:
    return os.stat(path).st_mtime_ns, path


def _prune_oldest_turn_files(wire_log_dir: str, just_written_filename: str) -> None:
    try:
        with os.scandir(wire_log_dir) as entries:
            prunable_paths = [
                entry.path for entry in entries if _is_turn_file(entry) and entry.name != just_written_filename
            ]
        excess_count = len(prunable_paths) - (MAX_TURN_FILES - 1)
        if excess_count <= 0:
            return
        for stale_path in sorted(prunable_paths, key=_oldest_first)[:excess_count]:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(stale_path)
    except OSError as exc:
        logger.warning("Failed to prune wire log turn files: %s", exc)


def _rotate_transactions_jsonl(wire_log_dir: str) -> None:
    jsonl_path = os.path.join(wire_log_dir, TRANSACTIONS_FILENAME)
    try:
        if os.path.getsize(jsonl_path) > MAX_TRANSACTIONS_JSONL_BYTES:
            os.replace(jsonl_path, os.path.join(wire_log_dir, TRANSACTIONS_BACKUP_FILENAME))
    except OSError as exc:
        logger.warning("Failed to rotate wire log %s: %s", TRANSACTIONS_FILENAME, exc)


def persist_transaction(record: dict[str, Any], wire_log_dir: str) -> None:
    try:
        os.makedirs(wire_log_dir, mode=OWNER_ONLY_DIR_MODE, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(wire_log_dir, OWNER_ONLY_DIR_MODE)
        turn_filename = _turn_filename(record)
        _write_turn_file(record, os.path.join(wire_log_dir, turn_filename))
        _append_transaction_line(record, os.path.join(wire_log_dir, TRANSACTIONS_FILENAME))
        _prune_oldest_turn_files(wire_log_dir, turn_filename)
        _rotate_transactions_jsonl(wire_log_dir)
    except Exception as exc:  # why: persisting telemetry must never fail the request
        logger.warning("Failed to persist wire log transaction: %s", exc)
