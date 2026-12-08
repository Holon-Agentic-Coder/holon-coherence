from __future__ import annotations

import json
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import pytest

from holon_coherence.benchmark.__main__ import main
from holon_coherence.benchmark.held_out_suite import run_held_out_suite
from holon_coherence.benchmark.held_out_tasks import HELD_OUT_TASKS
from holon_coherence.benchmark.pass_at_1 import (
    METRIC,
    SCHEMA_VERSION,
    BenchmarkTask,
    report_to_json,
    run_pass_at_1,
    write_report,
)

FIXED_TIME = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
REPORT_KEYS = {
    "metric",
    "schema_version",
    "commit_sha",
    "created_at",
    "total",
    "passed",
    "open_tasks",
    "pass_at_1",
    "results",
}


def fixed_clock() -> datetime:
    return FIXED_TIME


def _tasks(*task_ids: str) -> list[BenchmarkTask]:
    return [BenchmarkTask(task_id, "#1 abcdef0") for task_id in task_ids]


def test_report_json_has_contract_keys_and_sorted_results() -> None:
    report = run_pass_at_1("abcdef1", _tasks("b", "c", "a"), lambda task: task.task_id != "c", fixed_clock)
    text = report_to_json(report)
    document = json.loads(text)
    assert set(document) == REPORT_KEYS
    assert document["metric"] == METRIC == "held_out_pass_at_1"
    assert document["schema_version"] == SCHEMA_VERSION == 1
    assert document["created_at"] == FIXED_TIME.isoformat()
    assert (document["total"], document["passed"], document["open_tasks"]) == (3, 2, 1)
    assert document["results"] == [
        {"task_id": "a", "passed": True},
        {"task_id": "b", "passed": True},
        {"task_id": "c", "passed": False},
    ]
    assert text == json.dumps(document, sort_keys=True, indent=2) + "\n"


def test_pass_at_1_is_rounded_to_six_places() -> None:
    report = run_pass_at_1("abcdef1", _tasks("a", "b", "c"), lambda task: task.task_id == "a", fixed_clock)
    assert report.pass_at_1 == 0.333333


def test_zero_task_report_scores_zero() -> None:
    report = run_pass_at_1("abcdef1", [], lambda task: True, fixed_clock)
    assert (report.total, report.passed, report.open_tasks, report.pass_at_1, report.results) == (0, 0, 0, 0.0, ())


def test_full_suite_report_open_tasks_matches_failed_results() -> None:
    report = run_held_out_suite("abcdef1", fixed_clock)
    document = json.loads(report_to_json(report))
    assert report.open_tasks == sum(1 for result in report.results if not result.passed)
    assert document["open_tasks"] == sum(1 for item in document["results"] if not item["passed"])


def test_write_report_creates_parent_directories(tmp_path: Path) -> None:
    report = run_pass_at_1("abcdef1", _tasks("a"), lambda task: True, fixed_clock)
    out = tmp_path / "nested" / "report.json"
    write_report(report, out)
    assert out.read_text(encoding="utf-8") == report_to_json(report)


def test_cli_writes_lower_cased_commit_sha(tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    assert main(["--commit-sha", "ABCDEF1", "--out", str(out)]) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["commit_sha"] == "abcdef1"
    assert document["total"] == len(HELD_OUT_TASKS)


@pytest.mark.parametrize("sha", ["xyz1234", "abcdef", "a" * 41, ""])
def test_cli_rejects_invalid_commit_sha(tmp_path: Path, sha: str) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--commit-sha", sha, "--out", str(tmp_path / "report.json")])
    assert excinfo.value.code != 0
    assert not (tmp_path / "report.json").exists()


def test_two_suite_runs_with_fixed_clock_are_byte_identical() -> None:
    first = report_to_json(run_held_out_suite("abcdef1", fixed_clock))
    second = report_to_json(run_held_out_suite("abcdef1", fixed_clock))
    assert first == second


def _forbidden(*_args: object, **_kwargs: object) -> NoReturn:
    raise AssertionError("held-out evaluators must stay offline and clock-free")


def test_suite_never_touches_subprocess_sockets_or_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        for module, name in (
            (subprocess, "run"),
            (subprocess, "Popen"),
            (socket, "socket"),
            (socket, "create_connection"),
            (socket, "getaddrinfo"),
            (time, "time"),
            (time, "monotonic"),
        ):
            patch.setattr(module, name, _forbidden)
        report = run_held_out_suite("abcdef1", fixed_clock)
    assert report.total == len(HELD_OUT_TASKS)
