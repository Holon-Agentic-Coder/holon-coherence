from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

METRIC = "held_out_pass_at_1"
SCHEMA_VERSION = 1
PASS_AT_1_DIGITS = 6

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class BenchmarkTask:
    task_id: str
    provenance: str


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    passed: bool


@dataclass(frozen=True)
class PassAtOneReport:
    commit_sha: str
    created_at: str
    total: int
    passed: int
    open_tasks: int
    pass_at_1: float
    results: tuple[TaskResult, ...]


def utc_now() -> datetime:
    return datetime.now(UTC)


def run_pass_at_1(
    commit_sha: str,
    tasks: Iterable[BenchmarkTask],
    evaluate: Callable[[BenchmarkTask], bool],
    clock: Clock,
) -> PassAtOneReport:
    results = tuple(sorted((TaskResult(task.task_id, evaluate(task)) for task in tasks), key=lambda r: r.task_id))
    total = len(results)
    passed = sum(1 for result in results if result.passed)
    return PassAtOneReport(
        commit_sha=commit_sha,
        created_at=clock().isoformat(),
        total=total,
        passed=passed,
        open_tasks=total - passed,
        pass_at_1=round(passed / total, PASS_AT_1_DIGITS) if total else 0.0,
        results=results,
    )


def report_to_json(report: PassAtOneReport) -> str:
    document = {
        "metric": METRIC,
        "schema_version": SCHEMA_VERSION,
        "commit_sha": report.commit_sha,
        "created_at": report.created_at,
        "total": report.total,
        "passed": report.passed,
        "open_tasks": report.open_tasks,
        "pass_at_1": report.pass_at_1,
        "results": [{"task_id": result.task_id, "passed": result.passed} for result in report.results],
    }
    return json.dumps(document, sort_keys=True, indent=2) + "\n"


def write_report(report: PassAtOneReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report_to_json(report), encoding="utf-8")
