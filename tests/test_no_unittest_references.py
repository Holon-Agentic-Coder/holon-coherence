from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD_PATH = "tests/test_no_unittest_references.py"
TOKEN = "unittest"
PROVENANCE_PREFIXES = ("holon-knowledge/ledger/", "plans/", "executions/", "intents/")
ALLOWLIST = frozenset(
    {
        "docs/methods/openbrain_memory.md",
        "tests/commands/conftest.py",
        "tests/commands/test_ab_test.py",
        "tests/commands/test_agents.py",
        "tests/commands/test_ca.py",
        "tests/commands/test_docker_ops.py",
        "tests/commands/test_endpoints.py",
        "tests/commands/test_metrics.py",
        "tests/commands/test_runner.py",
        "tests/commands/test_start.py",
        "tests/commands/test_start_web.py",
        "tests/commands/test_web_token.py",
        "tests/test_cli.py",
        "tests/test_coherence.py",
        "tests/test_mitm_addon.py",
        "tests/test_proxy_lifecycle.py",
    }
)


def _tracked_files() -> list[str]:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout, so there are no tracked files to list")
    result = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True)
    return [path for path in result.stdout.decode("utf-8").split("\0") if path]


def _mentions_unittest(rel: str) -> bool:
    file_path = REPO_ROOT / rel
    if not file_path.is_file():
        return False
    try:
        text = file_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return False
    return TOKEN in text


def _scanned_files() -> list[str]:
    return [path for path in _tracked_files() if not path.startswith(PROVENANCE_PREFIXES) and path != GUARD_PATH]


def test_no_unittest_reference_outside_allowlist() -> None:
    offenders = sorted(path for path in _scanned_files() if path not in ALLOWLIST and _mentions_unittest(path))
    assert offenders == [], f"migrate these files to pure pytest (monkeypatch and local fakes): {offenders}"


def test_allowlist_only_shrinks() -> None:
    stale = sorted(path for path in ALLOWLIST if not _mentions_unittest(path))
    assert stale == [], f"delete these entries from ALLOWLIST, they no longer mention {TOKEN}: {stale}"


def test_allowlist_is_disjoint_from_skipped_paths() -> None:
    skipped = sorted(path for path in ALLOWLIST if path.startswith(PROVENANCE_PREFIXES) or path == GUARD_PATH)
    assert skipped == []
