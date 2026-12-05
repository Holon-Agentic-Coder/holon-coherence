from __future__ import annotations

import contextlib
import json
import logging
import os
from typing import Any

from holon_coherence.wire_log_files import existing_transaction_log_paths

logger = logging.getLogger(__name__)


def _peek_first_char(f: Any) -> str:
    pos = f.tell()
    first_char = ""
    while True:
        ch = f.read(1)
        if not ch:
            break
        if not ch.isspace():
            first_char = ch
            break
    f.seek(pos)
    return first_char


def _parse_json_array_stream(file_obj: Any, file_path: str) -> list[dict[str, Any]]:
    try:
        data = json.load(file_obj)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        return []
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON array in {file_path}: {exc}") from exc


def _parse_jsonl_stream(file_obj: Any, file_path: str) -> list[dict[str, Any]]:
    transactions: list[dict[str, Any]] = []
    for line_idx, line in enumerate(file_obj, 1):
        line_str = line.strip()
        if not line_str:
            continue
        try:
            obj = json.loads(line_str)
            if isinstance(obj, dict):
                transactions.append(obj)
        except json.JSONDecodeError as exc:
            logger.debug("Skipping unparseable JSON line %d in %s: %s", line_idx, file_path, exc)
    return transactions


def _read_trace_records(file_path: str) -> list[dict[str, Any]]:
    with open(file_path, encoding="utf-8-sig") as f:
        if _peek_first_char(f) == "[":
            return _parse_json_array_stream(f, file_path)
        return _parse_jsonl_stream(f, file_path)


def load_trace_transactions(file_path: str) -> list[dict[str, Any]]:
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Trace file not found: {file_path}")

    transactions = _read_trace_records(file_path)
    if not transactions:
        raise ValueError(f"No valid transaction records found in {file_path}")

    return transactions


def _load_single_trace_candidate(file_path: str) -> list[dict[str, Any]]:
    if file_path.endswith(".jsonl"):
        with contextlib.suppress(Exception):
            return load_trace_transactions(file_path)
    elif os.path.basename(file_path).startswith("turn_") and file_path.endswith(".json"):
        with contextlib.suppress(Exception), open(file_path, encoding="utf-8-sig") as f:
            obj = json.load(f)
            if isinstance(obj, dict):
                return [obj]
    return []


def _load_trace_directory(dir_path: str) -> list[dict[str, Any]]:
    log_paths = existing_transaction_log_paths(dir_path)
    txs = [tx for log_path in log_paths for tx in _read_trace_records(log_path)]
    if log_paths:
        return txs or load_trace_transactions(log_paths[-1])
    for root, _, files in os.walk(dir_path):
        for file in sorted(files):
            txs.extend(_load_single_trace_candidate(os.path.join(root, file)))
    if not txs:
        raise ValueError(f"No valid transaction records found in directory: {dir_path}")
    return txs


def load_transactions_from_path(path: str) -> list[dict[str, Any]]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Trace path not found: {path}")

    return _load_trace_directory(path) if os.path.isdir(path) else load_trace_transactions(path)
