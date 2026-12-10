import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
WORKFLOWS = (
    "make.yml",
    "test-unit.yml",
    "test-hygiene.yml",
    "test-integration.yml",
    "docker-build.yml",
    "test-commit-trailers.yml",
    "test-ledger-invariants.yml",
    "test-no-harness-references.yml",
)
SHA_ENV = re.compile(r"^\s+(BASE|HEAD)_SHA: (.*)$", re.MULTILINE)
MACOS_WORKFLOWS = (("make.yml", "make"), ("test-unit.yml", "unit"))
MACOS_EVENTS = ("merge_group", "schedule", "workflow_dispatch")
CRON_LINE = re.compile(r'^    - cron: "(\d{1,2}) (\d{1,2}) \* \* \*"$', re.MULTILINE)
MERGE_GROUP_GRANT = 'if [ "$GITHUB_EVENT_NAME" = "merge_group" ]; then export HOLON_ALLOW_MODULE_BUDGET_CHANGE=1; fi'


def _read(workflow: str) -> str:
    return (WORKFLOWS_DIR / workflow).read_text(encoding="utf-8")


def _on_block(text: str) -> str:
    start = text.index("\non:\n") + len("\non:\n")
    ends = [text.find(key, start) for key in ("\npermissions:", "\njobs:")]
    end = min(index for index in ends if index != -1)
    return "\n" + text[start:end] + "\n"


def _step_block(text: str, step_name: str) -> str:
    matches = [block for block in text.split("     - name:") if block.startswith(f" {step_name}\n")]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize("workflow", WORKFLOWS)
def test_workflow_triggers_on_merge_group_next_to_pull_request(workflow: str) -> None:
    on_block = _on_block(_read(workflow))
    assert "\n  pull_request:" in on_block
    assert "\n  merge_group:\n    types: [checks_requested]\n" in on_block
    assert on_block.index("\n  pull_request:") < on_block.index("\n  merge_group:")


@pytest.mark.parametrize("workflow", [name for name in WORKFLOWS if name != "test-hygiene.yml"])
def test_sha_env_values_fall_back_to_merge_group(workflow: str) -> None:
    for kind, value in SHA_ENV.findall(_read(workflow)):
        side = kind.lower()
        expected = f"${{{{ github.event.pull_request.{side}.sha || github.event.merge_group.{side}_sha }}}}"
        assert value == expected


def test_sha_fallback_checks_are_not_vacuous() -> None:
    matches = [
        match
        for name in ("test-ledger-invariants.yml", "test-no-harness-references.yml")
        for match in SHA_ENV.findall(_read(name))
    ]
    assert len(matches) >= 2


def test_trailer_check_runs_only_on_pull_request() -> None:
    block = _step_block(_read("test-commit-trailers.yml"), "Check commit trailers")
    assert "if: github.event_name == 'pull_request'" in block


def test_hygiene_grants_budget_change_only_on_merge_group() -> None:
    text = _read("test-hygiene.yml")
    assert text.count("export HOLON_ALLOW_MODULE_BUDGET_CHANGE=1") == 1
    budget_block = _step_block(text, "Check module line budgets")
    assert any(line.strip() == MERGE_GROUP_GRANT for line in budget_block.splitlines())
    assert "contains(github.event.pull_request.labels.*.name, 'module-budget-change') && '1' || ''" in budget_block
    assert "--verify-base" in budget_block
    actor_block = _step_block(text, "Check module budget label actor")
    assert 'if [ "$GITHUB_EVENT_NAME" = "pull_request" ]; then' in actor_block
    assert "BASE_SHA: ${{ github.event.pull_request.base.sha }}\n" in actor_block
    assert "HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n" in actor_block


@pytest.mark.parametrize("workflow", [workflow for workflow, _ in MACOS_WORKFLOWS])
def test_macos_legs_run_only_on_merge_group_schedule_and_dispatch(workflow: str) -> None:
    text = _read(workflow)
    lines = [line.strip() for line in text.splitlines()]
    condition_lines = [line for line in lines if line.startswith("if: github.event_name != 'merge_group'")]
    assert len(condition_lines) == 1
    condition = condition_lines[0]
    assert "||" not in condition
    clauses = [clause.strip() for clause in condition.removeprefix("if: ").split("&&")]
    assert clauses == [f"github.event_name != '{event}'" for event in MACOS_EVENTS]
    assert text.count("github.event_name != 'merge_group'") == 1


@pytest.mark.parametrize("workflow", [workflow for workflow, _ in MACOS_WORKFLOWS])
def test_macos_workflows_run_daily_on_schedule(workflow: str) -> None:
    on_block = _on_block(_read(workflow))
    assert "\n  schedule:\n" in on_block
    schedules = CRON_LINE.findall(on_block)
    assert len(schedules) == 1
    minute, hour = (int(value) for value in schedules[0])
    assert 0 <= minute <= 59
    assert 0 <= hour <= 23
    assert "\n  workflow_dispatch:" in on_block
    assert "\n  merge_group:" in on_block


@pytest.mark.parametrize(("workflow", "job_id"), MACOS_WORKFLOWS)
def test_macos_workflows_keep_required_check_names(workflow: str, job_id: str) -> None:
    text = _read(workflow)
    assert text.count("    name: macOS gate\n") == 1
    assert text.count("        os: [ubuntu-latest, macos-latest]\n") == 1
    assert text.count(f"\n  {job_id}:\n") == 1
    job_head = text.split(f"\n  {job_id}:\n", 1)[1].split("    needs: gate\n", 1)[0]
    if job_id == "make":
        assert job_head == "    name: make (${{ matrix.os }})\n"
    else:
        assert job_head == ""
