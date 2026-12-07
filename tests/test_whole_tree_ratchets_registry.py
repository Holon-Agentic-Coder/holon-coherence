from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "holon-config" / "hygiene" / "whole_tree_ratchets.json"
EXPECTED_KEYS = frozenset({"schema_version", "scan_roots", "ratchet_files"})
EXPECTED_SCAN_ROOTS = ("src", "scripts")
EXPLICIT_WHOLE_TREE_GATE_TESTS = frozenset(
    {
        "tests/test_module_budgets.py",
        "tests/test_typecheck_gate.py",
    }
)


def _load_registry() -> dict[str, Any]:
    raw: Any = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict), f"Expected JSON object in {CONFIG_PATH}"
    return raw


def _assert_normalized_rel_paths(entries: Any) -> list[str]:
    assert isinstance(entries, list) and entries, "Expected non-empty list of relative paths"
    paths: list[str] = []
    for entry in entries:
        assert isinstance(entry, str) and entry, f"Expected non-empty path string, got {entry!r}"
        assert not entry.startswith("/"), f"Path must be relative: {entry!r}"
        assert "\\" not in entry, f"Path must use POSIX separators: {entry!r}"
        assert not entry.endswith("/"), f"Path must not have trailing slash: {entry!r}"
        assert ".." not in Path(entry).parts, f"Path must not traverse parent directories: {entry!r}"
        paths.append(entry)
    assert len(paths) == len(set(paths)), f"Duplicate entries found: {paths}"
    return paths


def test_registry_schema_is_valid() -> None:
    assert CONFIG_PATH.is_file(), f"Missing whole-tree ratchets registry: {CONFIG_PATH}"
    data = _load_registry()
    assert set(data.keys()) == EXPECTED_KEYS
    assert type(data["schema_version"]) is int
    assert data["schema_version"] == 1

    scan_roots = _assert_normalized_rel_paths(data["scan_roots"])
    assert scan_roots == list(EXPECTED_SCAN_ROOTS)

    ratchet_files = _assert_normalized_rel_paths(data["ratchet_files"])
    assert ratchet_files == sorted(ratchet_files)


def test_declared_scan_roots_and_ratchet_files_exist_on_disk() -> None:
    data = _load_registry()
    scan_roots = _assert_normalized_rel_paths(data["scan_roots"])
    ratchet_files = _assert_normalized_rel_paths(data["ratchet_files"])

    for root in scan_roots:
        root_path = REPO_ROOT / root
        assert root_path.is_dir(), f"Declared scan root directory does not exist: {root}"

    for rel_path in ratchet_files:
        file_path = REPO_ROOT / rel_path
        assert file_path.is_file(), f"Declared ratchet file does not exist: {rel_path}"


def test_all_whole_tree_ratchet_tests_are_registered() -> None:
    data = _load_registry()
    registered = set(_assert_normalized_rel_paths(data["ratchet_files"]))
    tests_dir = REPO_ROOT / "tests"

    discovered: set[str] = set(EXPLICIT_WHOLE_TREE_GATE_TESTS)
    for pattern in ("test_*_ratchet.py", "test_*_baseline.py"):
        for path in tests_dir.glob(pattern):
            discovered.add(path.relative_to(REPO_ROOT).as_posix())

    missing = sorted(discovered - registered)
    assert not missing, f"Unregistered whole-tree ratchet tests: {missing}"
    assert "scripts/check_module_budgets.py" in registered
