from __future__ import annotations

import os

__all__ = [
    "TRANSACTIONS_BACKUP_FILENAME",
    "TRANSACTIONS_FILENAME",
    "TURN_FILE_PREFIX",
    "TURN_FILE_SUFFIX",
    "existing_transaction_log_paths",
]

TRANSACTIONS_FILENAME = "transactions.jsonl"
TRANSACTIONS_BACKUP_FILENAME = f"{TRANSACTIONS_FILENAME}.1"
TURN_FILE_PREFIX = "turn_"
TURN_FILE_SUFFIX = ".json"


def existing_transaction_log_paths(wire_log_dir: str) -> list[str]:
    oldest_first_filenames = (TRANSACTIONS_BACKUP_FILENAME, TRANSACTIONS_FILENAME)
    candidate_paths = (os.path.join(wire_log_dir, filename) for filename in oldest_first_filenames)
    return [path for path in candidate_paths if os.path.isfile(path)]
