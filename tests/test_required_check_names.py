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

# why: workflows are authored with either suffix; globbing only one would let a duplicate hide.
WORKFLOW_GLOBS: tuple[str, ...] = ("*.yml", "*.yaml")

JOBS_BLOCK_LINE = re.compile(r"^jobs:\s*(#.*)?$")
JOB_ID_LINE = re.compile(r"^  ([a-z][a-z0-9_-]*):$")
JOB_NAME_LINE = re.compile(r"^    name:\s*(.*?)\s*(#.*)?$")
RUNS_ON_LINE = re.compile(r"^    runs-on:\s*(.*?)\s*(#.*)?$")
MATRIX_BLOCK_LINE = re.compile(r"^      matrix:\s*(#.*)?$")
MATRIX_OS_INLINE_LINE = re.compile(r"^        os:\s*\[(.*)\]\s*(#.*)?$")
MATRIX_OS_KEY_LINE = re.compile(r"^        os:")


class _Job:
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self.name: str | None = None
        self.runs_on: str | None = None
        self.os_values: list[str] | None = None


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _jobs_block_lines(text: str) -> list[str]:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if JOBS_BLOCK_LINE.match(line):
            body: list[str] = []
            for follow in lines[index + 1 :]:
                if follow.strip() == "":
                    continue
                if not follow.startswith(" "):
                    break
                body.append(follow)
            return body
    return []


def _parse_job_line(job: _Job, line: str, matrix_open: bool, source: str) -> bool:
    if line.startswith("    ") and not line.startswith("      "):
        matrix_open = False
    if MATRIX_BLOCK_LINE.match(line):
        return True
    match = JOB_NAME_LINE.match(line)
    if match:
        job.name = _unquote(match.group(1).strip())
        return matrix_open
    match = RUNS_ON_LINE.match(line)
    if match:
        job.runs_on = _unquote(match.group(1).strip())
        return matrix_open
    if not matrix_open:
        return False
    inline = MATRIX_OS_INLINE_LINE.match(line)
    if inline is not None:
        job.os_values = [_unquote(value.strip()) for value in inline.group(1).split(",") if value.strip()]
        return True
    if MATRIX_OS_KEY_LINE.match(line):
        raise AssertionError(
            f"{source}: unsupported matrix os shape for job {job.job_id!r}: {line!r} "
            "(author the matrix as an inline `os: [value]` list)"
        )
    return matrix_open


def _validate(jobs: list[_Job], source: str) -> None:
    if not jobs:
        raise AssertionError(f"{source}: jobs: block produced no parsable jobs")
    for job in jobs:
        if job.runs_on is not None and "matrix.os" in job.runs_on and job.os_values is None:
            raise AssertionError(f"{source}: job {job.job_id!r} runs on matrix.os with no parsable os matrix")


def _jobs_from_text(text: str, source: str) -> list[_Job]:
    jobs: list[_Job] = []
    current: _Job | None = None
    matrix_open = False
    for line in _jobs_block_lines(text):
        if line.startswith("  ") and not line.startswith("   "):
            # why: only job ids are legal at two-space indent, so an unknown shape must fail loudly
            match = JOB_ID_LINE.match(line)
            if match is None:
                raise AssertionError(f"{source}: unrecognised jobs-block entry: {line!r}")
            current = _Job(match.group(1))
            jobs.append(current)
            matrix_open = False
            continue
        if current is None:
            continue
        matrix_open = _parse_job_line(current, line, matrix_open, source)
    _validate(jobs, source)
    return jobs


def _workflow_paths() -> list[Path]:
    seen: dict[str, Path] = {}
    for pattern in WORKFLOW_GLOBS:
        for path in WORKFLOWS_DIR.glob(pattern):
            if path.is_file():
                seen[path.name] = path
    return sorted(seen.values(), key=lambda path: path.name)


def _display_names(workflow: str, text: str) -> list[tuple[str, str, str]]:
    produced: list[tuple[str, str, str]] = []
    for job in _jobs_from_text(text, workflow):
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
    for path in _workflow_paths():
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


def test_all_workflow_suffixes_are_scanned() -> None:
    # why: pinned independently of WORKFLOW_GLOBS so dropping a suffix cannot keep this test green
    assert set(WORKFLOW_GLOBS) == {"*.yml", "*.yaml"}, f"unexpected workflow glob set: {WORKFLOW_GLOBS}"
    scanned = {path.name for path in _workflow_paths()}
    on_disk = {
        pattern: sorted(path.name for path in WORKFLOWS_DIR.glob(pattern) if path.is_file())
        for pattern in WORKFLOW_GLOBS
    }
    assert scanned == {name for names in on_disk.values() for name in names}, f"scanner missed: {on_disk}"


def test_unparsable_matrix_shape_fails_loudly() -> None:
    fixture = "jobs:\n  unit:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os:\n"
    try:
        _display_names("c.yaml", fixture)
    except AssertionError as error:
        assert "matrix" in str(error)
    else:
        raise AssertionError("unparsable matrix os shape was skipped instead of failing loudly")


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
