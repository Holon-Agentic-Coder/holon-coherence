from __future__ import annotations

import ast
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from holon_coherence.benchmark.held_out_defect_tasks import DEFECT_TASKS
from holon_coherence.benchmark.held_out_suite import (
    HANDLER_MAPS,
    Handler,
    build_suite,
    evaluate_task,
    merge_handlers,
    run_held_out_suite,
)
from holon_coherence.benchmark.held_out_tasks import HELD_OUT_TASKS, REGRESSION_TASKS
from holon_coherence.benchmark.pass_at_1 import BenchmarkTask

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_PACKAGE = "holon_coherence.benchmark"
BENCHMARK_DIR = REPO_ROOT / "src" / "holon_coherence" / "benchmark"
BENCHMARK_TEST_FILES = frozenset({"test_pass_at_1_benchmark.py", "test_held_out_suite_tasks.py"})
SCANNED_ROOTS = ("src", "scripts", "tests")
PROMPT_TEMPLATES = ("planner.template.md", "executor.template.md")
REGRESSION_PROVENANCE = re.compile(r"#\d+ [0-9a-f]{7}")
MIN_REGRESSION_TASKS = 20
MAX_REGRESSION_TASKS = 30
MIN_DEFECT_TASKS = 24
OPEN_DEFECT_TASK_IDS = (
    "defect_scrub_payload_aws_secret_access_key",
    "defect_scrub_payload_github_token",
    "defect_scrub_string_refresh_token_query",
    "defect_scrub_string_url_userinfo_password",
    "defect_merge_roles_merges_tool_results",
    "defect_safe_int_overflows_on_infinity",
    "defect_scrub_payload_webhook_secret",
    "defect_scrub_payload_camel_case_token",
    "defect_scrub_string_fragment_access_token",
    "defect_scrub_string_leading_form_password",
    "defect_scrub_string_empty_user_url_password",
    "defect_scrub_headers_bytes_authorization",
    "defect_merge_roles_drops_dict_content",
    "defect_host_address_accepts_mapped_bridge",
    "defect_scrub_string_json_aws_secret_access_key",
    "defect_scrub_string_bearer_header_line",
    "defect_scrub_payload_json_string_api_key",
    "defect_scrub_string_private_key_query",
    "defect_cache_scrub_header_pair_list",
)


def fixed_clock() -> datetime:
    return datetime(2026, 12, 5, tzinfo=UTC)


def _always_true() -> bool:
    return True


def test_regression_provenance_cites_a_pr_and_short_sha() -> None:
    assert [task.task_id for task in REGRESSION_TASKS if not REGRESSION_PROVENANCE.fullmatch(task.provenance)] == []


def test_defect_provenance_is_a_defect_description() -> None:
    assert all(task.provenance.startswith("defect: ") for task in DEFECT_TASKS)
    assert all(task.task_id.startswith("defect_") for task in DEFECT_TASKS)


def test_task_counts_and_unique_ids() -> None:
    task_ids = [task.task_id for task in HELD_OUT_TASKS]
    assert len(task_ids) == len(set(task_ids))
    assert MIN_REGRESSION_TASKS <= len(REGRESSION_TASKS) <= MAX_REGRESSION_TASKS
    assert len(DEFECT_TASKS) >= MIN_DEFECT_TASKS
    assert HELD_OUT_TASKS == REGRESSION_TASKS + DEFECT_TASKS


def test_every_task_has_exactly_one_handler() -> None:
    handler_ids = [task_id for handler_map in HANDLER_MAPS for task_id in handler_map]
    assert sorted(handler_ids) == sorted(task.task_id for task in HELD_OUT_TASKS)
    assert set(build_suite()) == {task.task_id for task in HELD_OUT_TASKS}


def test_new_open_defect_tasks_are_registered_with_handlers() -> None:
    defect_ids = {task.task_id for task in DEFECT_TASKS}
    suite = build_suite()
    for task_id in OPEN_DEFECT_TASK_IDS:
        assert task_id in defect_ids
        assert sum(task_id in handler_map for handler_map in HANDLER_MAPS) == 1
        assert task_id in suite


def test_merge_handlers_refuses_a_duplicate_handler() -> None:
    with pytest.raises(ValueError, match="more than one handler"):
        merge_handlers(({"a": _always_true}, {"a": _always_true}))


def test_build_suite_refuses_a_task_without_handler() -> None:
    with pytest.raises(LookupError, match="no handler"):
        build_suite([BenchmarkTask("orphan", "#1 abcdef0")], ({"a": _always_true},))


def test_run_refuses_missing_handler_before_evaluating() -> None:
    with pytest.raises(LookupError):
        run_held_out_suite("abcdef1", fixed_clock, (BenchmarkTask("orphan", "#1 abcdef0"),), ())


@pytest.mark.parametrize("task", REGRESSION_TASKS, ids=lambda task: task.task_id)
def test_regression_task_passes(task: BenchmarkTask) -> None:
    assert evaluate_task(task, build_suite())


def test_defect_tasks_are_scored_without_pinning_outcomes() -> None:
    report = run_held_out_suite("abcdef1", fixed_clock)
    scored = {result.task_id for result in report.results}
    assert {task.task_id for task in DEFECT_TASKS} <= scored


@pytest.mark.parametrize("error", [ValueError, TypeError, LookupError, AttributeError, KeyError])
def test_raising_handler_scores_false_without_aborting(error: type[Exception]) -> None:
    def broken() -> bool:
        raise error("broken task")

    tasks = (BenchmarkTask("broken", "#1 abcdef0"), BenchmarkTask("fine", "#1 abcdef0"))
    report = run_held_out_suite("abcdef1", fixed_clock, tasks, ({"broken": broken, "fine": _always_true},))
    assert [(result.task_id, result.passed) for result in report.results] == [("broken", False), ("fine", True)]


def test_unexpected_handler_error_propagates() -> None:
    def broken() -> bool:
        raise RuntimeError("not a task failure")

    suite: dict[str, Handler] = {"broken": broken}
    with pytest.raises(RuntimeError):
        evaluate_task(BenchmarkTask("broken", "#1 abcdef0"), suite)


def _imported_modules(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def _scanned_sources() -> list[Path]:
    return [
        path
        for root in SCANNED_ROOTS
        for path in sorted((REPO_ROOT / root).rglob("*.py"))
        if BENCHMARK_DIR not in path.parents and path.name not in BENCHMARK_TEST_FILES
    ]


def _imports_benchmark(module: str) -> bool:
    return module == BENCHMARK_PACKAGE or module.startswith(f"{BENCHMARK_PACKAGE}.")


def test_no_module_outside_the_benchmark_imports_it() -> None:
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in _scanned_sources()
        if any(_imports_benchmark(module) for module in _imported_modules(path))
    ]
    assert offenders == []


def test_import_scan_detects_a_benchmark_import(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text("from holon_coherence.benchmark.held_out_tasks import HELD_OUT_TASKS\n", encoding="utf-8")
    assert any(_imports_benchmark(module) for module in _imported_modules(probe))


@pytest.mark.parametrize("template", PROMPT_TEMPLATES)
def test_prompt_templates_never_mention_the_benchmark(template: str) -> None:
    text = (REPO_ROOT / "holon-config" / "prompts" / template).read_text(encoding="utf-8").lower()
    assert "benchmark" not in text
    assert "held_out" not in text
