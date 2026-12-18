from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

# why: contexts pinned from ruleset 29140384 (main required status checks), read 2026-12-18.
REQUIRED_CONTEXTS: tuple[str, ...] = (
    "hygiene (ubuntu-latest)",
    "unit (ubuntu-latest)",
    "unit (macos-latest)",
    "make (ubuntu-latest)",
    "make (macos-latest)",
    "integration (ubuntu-latest)",
    "docker-build",
    "ledger-invariants",
    "no-harness-references",
    "commit-trailers",
)

JOB_ID_LINE = re.compile(r"^  ([a-z][a-z0-9_-]*):$")
JOB_NAME_LINE = re.compile(r"^    name: (.+)$")
OS_LIST_LINE = re.compile(r"^        os: \[(.*)\]$")


class _Job:
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self.name: str | None = None
        self.os_values: list[str] | None = None


def _jobs_from_text(text: str) -> list[_Job]:
    jobs: list[_Job] = []
    current: _Job | None = None
    in_jobs_block = False
    for line in text.splitlines():
        if line == "jobs:":
            in_jobs_block = True
            continue
        if not in_jobs_block:
            continue
        if line and not line.startswith(" "):
            break
        match = JOB_ID_LINE.match(line)
        if match:
            current = _Job(match.group(1))
            jobs.append(current)
            continue
        if current is None:
            continue
        match = JOB_NAME_LINE.match(line)
        if match:
            current.name = match.group(1).strip()
            continue
        match = OS_LIST_LINE.match(line)
        if match:
            current.os_values = [value.strip().strip("'\"") for value in match.group(1).split(",")]
    return jobs


def _display_names(workflow: str, text: str) -> list[tuple[str, str, str]]:
    produced: list[tuple[str, str, str]] = []
    for job in _jobs_from_text(text):
        base = job.name if job.name is not None else job.job_id
        if job.os_values:
            for os_value in job.os_values:
                if "${{ matrix.os }}" in base:
                    name = base.replace("${{ matrix.os }}", os_value)
                else:
                    name = f"{base} ({os_value})"
                produced.append((name, workflow, job.job_id))
        else:
            produced.append((base, workflow, job.job_id))
    return produced


def _collisions(pairs: list[tuple[str, str, str]]) -> dict[str, list[tuple[str, str]]]:
    grouped: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for name, workflow, job_id in pairs:
        grouped[name].append((workflow, job_id))
    return {name: producers for name, producers in grouped.items() if len(producers) > 1}


def _produced_pairs() -> list[tuple[str, str, str]]:
    pairs: list[tuple[str, str, str]] = []
    for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
        pairs.extend(_display_names(path.name, path.read_text(encoding="utf-8")))
    return pairs


def test_no_duplicate_required_context() -> None:
    collisions = {
        name: producers for name, producers in _collisions(_produced_pairs()).items() if name in REQUIRED_CONTEXTS
    }
    assert collisions == {}, f"required contexts produced by more than one job: {collisions}"


def test_every_required_context_has_exactly_one_producer() -> None:
    counts: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for name, workflow, job_id in _produced_pairs():
        if name in REQUIRED_CONTEXTS:
            counts[name].append((workflow, job_id))
    missing = [context for context in REQUIRED_CONTEXTS if len(counts[context]) == 0]
    assert missing == [], f"required contexts no workflow produces: {missing}"
    duplicated = {name: producers for name, producers in counts.items() if len(producers) > 1}
    assert duplicated == {}, f"required contexts produced by more than one job: {duplicated}"


def test_collision_helper_is_not_vacuous() -> None:
    fixture_a = "jobs:\n  unit:\n    strategy:\n      matrix:\n        os: [ubuntu-latest]\n"
    fixture_b = "jobs:\n  unit:\n    strategy:\n      matrix:\n        os: [ubuntu-latest]\n"
    pairs = _display_names("a.yml", fixture_a) + _display_names("b.yml", fixture_b)
    collisions = _collisions(pairs)
    assert "unit (ubuntu-latest)" in collisions
    assert collisions["unit (ubuntu-latest)"] == [("a.yml", "unit"), ("b.yml", "unit")]


def test_macos_gate_duplicate_is_allowed() -> None:
    pairs = _produced_pairs()
    gate_producers = {(workflow, job_id) for name, workflow, job_id in pairs if name == "macOS gate"}
    assert gate_producers == {("make.yml", "gate"), ("test-unit.yml", "gate")}
    assert "macOS gate" not in REQUIRED_CONTEXTS
