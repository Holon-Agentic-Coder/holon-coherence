from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from scripts.check_ledger_stores import EXPECTED_LEDGER_STORES, check_ledger_store_paths
from scripts.ci_bookkeeping_api import (
    CHECK_RUNS_PAGE_SIZE,
    CheckRunInfo,
    CompareResult,
    GitHubApiError,
    GitHubBookkeepingClient,
)
from scripts.ci_bookkeeping_gate import (
    MAX_COMPARE_FILES,
    all_bookkeeping_files,
    evaluate_gate,
    is_bookkeeping_path,
    main,
)
from tests.test_repo_hygiene import NESTED_FORBIDDEN_DIRS, forbidden_dir, is_exempt

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_NAME = "unit (ubuntu-latest)"
SKIP_CONDITION = "steps.bookkeeping_gate.outputs.skip != 'true'"
MACOS_SKIP_CONDITION = "steps.macos_gate.outputs.skip != 'true'"
MACOS_EVENT_CONDITION = (
    "if: github.event_name != 'merge_group' && github.event_name != 'schedule' "
    "&& github.event_name != 'workflow_dispatch'"
)
MERGE_SHA = "m1"
SYNC_EVENT: dict[str, Any] = {
    "action": "synchronize",
    "before": "c0",
    "after": "c1",
    "pull_request": {"base": {"sha": "b0"}},
}
ALLOWED_PATHS = (
    "plans/foo.md",
    "plans/I-1/P-1.md",
    "executions/E-1.md",
    "holon-knowledge/ledger/plans.jsonl",
    "holon-knowledge/ledger/pending/executions/E-1.jsonl",
)


class FakeBookkeepingClient:
    def __init__(
        self,
        compares: dict[tuple[str, str], CompareResult | Exception] | None = None,
        check_runs: dict[str, tuple[CheckRunInfo, ...] | Exception] | None = None,
        parents: dict[str, tuple[str, ...] | Exception] | None = None,
    ) -> None:
        self._compares = compares or {}
        self._check_runs = check_runs or {}
        self._parents = parents or {}
        self.check_run_queries: list[str] = []

    def compare_commits(self, before: str, after: str) -> CompareResult:
        result = self._compares[(before, after)]
        if isinstance(result, Exception):
            raise result
        return result

    def commit_parents(self, sha: str) -> tuple[str, ...]:
        result = self._parents[sha]
        if isinstance(result, Exception):
            raise result
        return result

    def list_check_runs(self, sha: str, check_name: str) -> tuple[CheckRunInfo, ...]:
        self.check_run_queries.append(sha)
        result = self._check_runs.get(sha, ())
        if isinstance(result, Exception):
            raise result
        return result


def _run(status: str = "completed", conclusion: str | None = "success", name: str = CHECK_NAME) -> CheckRunInfo:
    return CheckRunInfo(name=name, status=status, conclusion=conclusion)


def _ahead(*files: tuple[str, str]) -> CompareResult:
    return CompareResult(status="ahead", files=files or (("plans/p1.md", "added"),))


def _sync_client(
    compare: CompareResult | Exception | None = None,
    runs: tuple[CheckRunInfo, ...] | Exception | None = None,
    base_compare: CompareResult | Exception | None = None,
    parents: tuple[str, ...] | Exception = ("b0", "c1"),
) -> FakeBookkeepingClient:
    return FakeBookkeepingClient(
        compares={
            ("c0", "c1"): _ahead() if compare is None else compare,
            ("b0", "c0"): _ahead(("src/app.py", "modified")) if base_compare is None else base_compare,
        },
        check_runs={"c0": (_run(),) if runs is None else runs},
        parents={MERGE_SHA: parents},
    )


def _pr_env(**overrides: str) -> dict[str, str]:
    base = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": MERGE_SHA,
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize("path", ALLOWED_PATHS)
def test_is_bookkeeping_path_allows_valid_paths(path: str) -> None:
    assert is_bookkeeping_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "",
        "src/holon_coherence/cli.py",
        "scripts/ci_bookkeeping_gate.py",
        "plans",
        "plans/script.py",
        "plans/notes.txt",
        "plans/data.json",
        "docs/readme.md",
        "../plans/a.md",
        "plans/../src/a.md",
        "/plans/a.md",
        "plans//a.md",
        "plans\\a.md",
        "plans/.hidden/a.md",
        "holon-config/hygiene/module_budgets.json",
        "holon-knowledge/notes.md",
        "holon-knowledge/kb/README.md",
        "holon-knowledge/kb/patterns/p.json",
        "holon-knowledge/kb/patterns/index.json",
        "holon-knowledge/other/extra.jsonl",
        "holon-knowledge/ledger/extra.jsonl",
        "holon-knowledge/ledger/pending.jsonl",
        "holon-knowledge/ledger/pending/plans.jsonl",
        "holon-knowledge/ledger/pending/other/x.jsonl",
        "holon-knowledge/ledger/pending/plans/sub/x.jsonl",
        "holon-knowledge/ledger/pending/plans/.gitkeep",
    ],
)
def test_is_bookkeeping_path_rejects_disallowed_paths(path: str) -> None:
    assert is_bookkeeping_path(path) is False


@pytest.mark.parametrize("name", sorted(NESTED_FORBIDDEN_DIRS))
def test_is_bookkeeping_path_rejects_forbidden_directories(name: str) -> None:
    assert is_bookkeeping_path(f"plans/{name}/a.md") is False
    assert is_bookkeeping_path(f"executions/{name}/e.md") is False


def test_allowed_paths_are_outside_the_tree_checks_of_the_skipped_unit_job() -> None:
    for path in ALLOWED_PATHS:
        assert is_exempt(path)
        assert not forbidden_dir(path)
    assert check_ledger_store_paths([*EXPECTED_LEDGER_STORES, *ALLOWED_PATHS]) == []


def test_markdown_is_not_bookkeeping_for_jobs_that_format_it() -> None:
    assert is_bookkeeping_path("plans/foo.md", allow_markdown=False) is False
    assert is_bookkeeping_path("executions/E-1.md", allow_markdown=False) is False
    assert is_bookkeeping_path("holon-knowledge/ledger/pending/plans/P-1.jsonl", allow_markdown=False) is True
    mixed = (("holon-knowledge/ledger/pending/plans/P-1.jsonl", "added"), ("plans/p1.md", "added"))
    assert all_bookkeeping_files(mixed) is True
    assert all_bookkeeping_files(mixed, allow_markdown=False) is False
    assert evaluate_gate(SYNC_EVENT, _pr_env(), _sync_client(), CHECK_NAME, allow_markdown=False).skip is False
    ledger_only = _sync_client(compare=_ahead(("holon-knowledge/ledger/pending/plans/P-1.jsonl", "added")))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), ledger_only, CHECK_NAME, allow_markdown=False).skip is True


def test_all_bookkeeping_files_handles_statuses_empty_and_truncation() -> None:
    assert all_bookkeeping_files((("plans/a.md", "added"), ("executions/e.md", "modified"))) is True
    assert all_bookkeeping_files((("src/a.py", "modified"),)) is False
    for status in ("removed", "renamed", "copied", "changed", "unchanged", ""):
        assert all_bookkeeping_files((("holon-knowledge/ledger/plans.jsonl", status),)) is False
    assert all_bookkeeping_files(()) is False
    truncated = tuple((f"plans/f{idx}.md", "added") for idx in range(MAX_COMPARE_FILES))
    assert all_bookkeeping_files(truncated) is False


def test_evaluate_gate_skips_bookkeeping_synchronize_on_green_previous_head() -> None:
    decision = evaluate_gate(SYNC_EVENT, _pr_env(), _sync_client(), CHECK_NAME)
    assert decision.skip is True
    assert "c0" in decision.reason


def test_evaluate_gate_skips_when_only_the_previous_head_has_check_runs() -> None:
    client = FakeBookkeepingClient(
        compares={
            ("c2", "c3"): _ahead(("executions/e3.md", "added")),
            ("b0", "c2"): _ahead(("src/app.py", "modified")),
        },
        check_runs={"c2": (_run(),)},
        parents={MERGE_SHA: ("b0", "c3")},
    )
    decision = evaluate_gate(dict(SYNC_EVENT, before="c2", after="c3"), _pr_env(), client, CHECK_NAME)
    assert decision.skip is True
    assert client.check_run_queries == ["c2"]


def test_evaluate_gate_runs_on_non_bookkeeping_synchronize() -> None:
    client = _sync_client(compare=_ahead(("plans/p1.md", "added"), ("src/app.py", "modified")))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME).skip is False


@pytest.mark.parametrize("status", ["diverged", "behind", "identical", "unknown"])
def test_evaluate_gate_fails_closed_on_non_ahead_compare_status(status: str) -> None:
    client = _sync_client(compare=CompareResult(status=status, files=(("plans/p1.md", "added"),)))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME).skip is False


@pytest.mark.parametrize("status", ["diverged", "behind", "unknown"])
def test_evaluate_gate_fails_closed_when_base_is_not_contained_in_previous_head(status: str) -> None:
    client = _sync_client(base_compare=CompareResult(status=status, files=()))
    decision = evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME)
    assert decision.skip is False
    assert "b0" in decision.reason
    assert client.check_run_queries == []


def test_evaluate_gate_skips_when_base_is_identical_to_previous_head() -> None:
    client = _sync_client(base_compare=CompareResult(status="identical", files=()))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME).skip is True


def test_evaluate_gate_fails_closed_when_payload_base_sha_is_stale() -> None:
    client = FakeBookkeepingClient(
        compares={
            ("c0", "c1"): _ahead(),
            ("b0", "c0"): _ahead(("src/app.py", "modified")),
            ("b1", "c0"): CompareResult(status="diverged", files=()),
        },
        check_runs={"c0": (_run(),)},
        parents={MERGE_SHA: ("b1", "c1")},
    )
    assert SYNC_EVENT["pull_request"]["base"]["sha"] == "b0"
    decision = evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME)
    assert decision.skip is False
    assert "b1" in decision.reason
    assert client.check_run_queries == []


def test_evaluate_gate_ignores_the_payload_base_sha() -> None:
    for pull_request in (None, {}, {"base": {"sha": "stale"}}):
        event = dict(SYNC_EVENT, pull_request=pull_request)
        assert evaluate_gate(event, _pr_env(), _sync_client(), CHECK_NAME).skip is True


@pytest.mark.parametrize("parents", [(), ("b0",), ("b0", "c0"), ("c1", "b0"), ("b0", "c1", "x")])
def test_evaluate_gate_fails_closed_when_tested_commit_is_not_a_merge_of_the_new_head(
    parents: tuple[str, ...],
) -> None:
    client = _sync_client(parents=parents)
    decision = evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME)
    assert decision.skip is False
    assert "not a merge" in decision.reason
    assert client.check_run_queries == []


def test_evaluate_gate_fails_closed_on_missing_merge_sha() -> None:
    for env in (_pr_env(GITHUB_SHA=""), {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_RUN_ATTEMPT": "1"}):
        decision = evaluate_gate(SYNC_EVENT, env, _sync_client(), CHECK_NAME)
        assert decision.skip is False
        assert "GITHUB_SHA" in decision.reason


@pytest.mark.parametrize(
    "runs",
    [
        (),
        (_run(conclusion="failure"),),
        (_run(), _run(conclusion="failure")),
        (_run(conclusion="failure"), _run()),
        (_run(), _run(conclusion="cancelled")),
        (_run(), _run(status="in_progress", conclusion=None)),
        (_run(), _run(status="queued", conclusion=None)),
        (_run(name="unit (macos-latest)"),),
    ],
)
def test_evaluate_gate_requires_every_run_of_the_check_to_be_green(runs: tuple[CheckRunInfo, ...]) -> None:
    assert evaluate_gate(SYNC_EVENT, _pr_env(), _sync_client(runs=runs), CHECK_NAME).skip is False


def test_evaluate_gate_accepts_repeated_green_runs() -> None:
    client = _sync_client(runs=(_run(), _run(), _run(conclusion="failure", name="unit (macos-latest)")))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), client, CHECK_NAME).skip is True


def test_evaluate_gate_rejects_non_pr_unsupported_action_and_reruns() -> None:
    client = _sync_client()
    assert evaluate_gate(SYNC_EVENT, _pr_env(GITHUB_EVENT_NAME="push"), client, CHECK_NAME).skip is False
    assert evaluate_gate(SYNC_EVENT, _pr_env(GITHUB_EVENT_NAME="workflow_dispatch"), client, CHECK_NAME).skip is False
    assert evaluate_gate(SYNC_EVENT, _pr_env(GITHUB_RUN_ATTEMPT="2"), client, CHECK_NAME).skip is False
    assert evaluate_gate(SYNC_EVENT, {"GITHUB_EVENT_NAME": "pull_request"}, client, CHECK_NAME).skip is False
    assert evaluate_gate(SYNC_EVENT, _pr_env(), client, "").skip is False
    for action in ("opened", "reopened", "labeled", "unlabeled"):
        assert evaluate_gate(dict(SYNC_EVENT, action=action), _pr_env(), client, CHECK_NAME).skip is False
    assert evaluate_gate(dict(SYNC_EVENT, after="c0"), _pr_env(), client, CHECK_NAME).skip is False


def test_evaluate_gate_fails_closed_on_api_errors() -> None:
    compare_err = _sync_client(compare=GitHubApiError("boom"))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), compare_err, CHECK_NAME).skip is False

    base_err = _sync_client(base_compare=GitHubApiError("base boom"))
    base_decision = evaluate_gate(SYNC_EVENT, _pr_env(), base_err, CHECK_NAME)
    assert base_decision.skip is False
    assert "base boom" in base_decision.reason
    assert base_err.check_run_queries == []

    parents_err = _sync_client(parents=GitHubApiError("parents boom"))
    parents_decision = evaluate_gate(SYNC_EVENT, _pr_env(), parents_err, CHECK_NAME)
    assert parents_decision.skip is False
    assert "parents boom" in parents_decision.reason
    assert parents_err.check_run_queries == []

    runs_err = _sync_client(runs=GitHubApiError("rate limited"))
    assert evaluate_gate(SYNC_EVENT, _pr_env(), runs_err, CHECK_NAME).skip is False


class _FakeHttpResponse(io.BytesIO):
    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_github_client_parses_responses_and_wraps_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    green = {"name": CHECK_NAME, "status": "completed", "conclusion": "success"}
    responses: list[dict[str, Any]] = [
        {"status": "ahead", "files": [{"filename": "plans/a.md", "status": "added"}]},
        {"total_count": 1, "check_runs": [green]},
        {"sha": "m1", "parents": [{"sha": "b0"}, {"sha": "c1"}]},
        {"status": "ahead", "files": [{"filename": "plans/a.md"}]},
        {"total_count": CHECK_RUNS_PAGE_SIZE, "check_runs": [green] * CHECK_RUNS_PAGE_SIZE},
    ]
    seen_urls: list[str] = []

    def fake_urlopen(req: urllib.request.Request, timeout: int = 15) -> _FakeHttpResponse:
        seen_urls.append(req.full_url)
        assert req.get_header("Authorization") == "Bearer tok"
        payload = json.dumps(responses.pop(0)).encode("utf-8")
        return _FakeHttpResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = GitHubBookkeepingClient(api_url="https://api.github.com", repo="org/repo", token="tok")
    assert client.compare_commits("c0", "c1") == CompareResult(status="ahead", files=(("plans/a.md", "added"),))
    assert client.list_check_runs("c0", CHECK_NAME) == (_run(),)
    assert client.commit_parents("m1") == ("b0", "c1")
    assert seen_urls == [
        "https://api.github.com/repos/org/repo/compare/c0...c1",
        "https://api.github.com/repos/org/repo/commits/c0/check-runs?check_name=unit%20%28ubuntu-latest%29&per_page=100",
        "https://api.github.com/repos/org/repo/git/commits/m1",
    ]
    with pytest.raises(GitHubApiError):
        client.compare_commits("c0", "c1")
    with pytest.raises(GitHubApiError):
        client.list_check_runs("c0", CHECK_NAME)

    def failing_urlopen(req: urllib.request.Request, timeout: int = 15) -> _FakeHttpResponse:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", failing_urlopen)
    with pytest.raises(GitHubApiError):
        client.compare_commits("c0", "c1")


@pytest.mark.parametrize(
    "payload",
    [[], {}, {"parents": None}, {"parents": ["b0", "c1"]}, {"parents": [{"sha": "b0"}, {"sha": ""}]}, {"parents": [7]}],
)
def test_github_client_rejects_malformed_commit_parents(monkeypatch: pytest.MonkeyPatch, payload: Any) -> None:
    def fake_urlopen(req: urllib.request.Request, timeout: int = 15) -> _FakeHttpResponse:
        return _FakeHttpResponse(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = GitHubBookkeepingClient(api_url="https://api.github.com", repo="org/repo", token="tok")
    with pytest.raises(GitHubApiError):
        client.commit_parents("m1")


def test_cli_main_writes_github_output_and_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out_file = tmp_path / "github_output.txt"
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(SYNC_EVENT), encoding="utf-8")

    monkeypatch.setattr(
        "scripts.ci_bookkeeping_gate.GitHubBookkeepingClient",
        lambda api_url, repo, token: _sync_client(),
    )
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": MERGE_SHA,
        "GITHUB_TOKEN": "tok",
        "GITHUB_REPOSITORY": "org/repo",
        "GITHUB_EVENT_PATH": str(event_file),
        "GITHUB_OUTPUT": str(out_file),
    }
    assert main(["--check-name", CHECK_NAME], env=env) == 0
    lines = out_file.read_text(encoding="utf-8").splitlines()
    assert "skip=true" in lines
    assert any(line.startswith("reason=") for line in lines)

    no_markdown_out = tmp_path / "no_markdown_output.txt"
    no_markdown_env = dict(env, GITHUB_OUTPUT=str(no_markdown_out))
    assert main(["--check-name", CHECK_NAME, "--allow-markdown", "false"], env=no_markdown_env) == 0
    assert "skip=false" in no_markdown_out.read_text(encoding="utf-8").splitlines()
    with pytest.raises(SystemExit):
        main(["--check-name", CHECK_NAME, "--allow-markdown", ""], env=no_markdown_env)

    bad_out = tmp_path / "bad_output.txt"
    assert main(["--check-name", CHECK_NAME], env={"GITHUB_OUTPUT": str(bad_out)}) == 0
    assert "skip=false" in bad_out.read_text(encoding="utf-8").splitlines()

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    bad_json_out = tmp_path / "bad_json_output.txt"
    bad_env = dict(env, GITHUB_EVENT_PATH=str(malformed), GITHUB_OUTPUT=str(bad_json_out))
    assert main(["--check-name", CHECK_NAME], env=bad_env) == 0
    assert "skip=false" in bad_json_out.read_text(encoding="utf-8").splitlines()


def _extract_job_blocks(yaml_text: str) -> dict[str, str]:
    jobs: dict[str, list[str]] = {}
    in_jobs = False
    current_job: str | None = None
    for line in yaml_text.splitlines():
        if not in_jobs:
            if line == "jobs:":
                in_jobs = True
            continue
        if line and not line.startswith(" "):
            break
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            current_job = line.strip()[:-1]
            assert current_job not in jobs
            jobs[current_job] = [line]
        elif current_job is not None:
            jobs[current_job].append(line)
    return {name: "\n".join(lines) for name, lines in jobs.items()}


def _extract_step_blocks(job_yaml_text: str) -> dict[str, str]:
    steps: dict[str, list[str]] = {}
    current_name: str | None = None
    for line in job_yaml_text.splitlines():
        stripped = line.lstrip()
        if line.startswith("      - name: "):
            current_name = stripped[len("- name: ") :].strip()
            assert current_name not in steps
            steps[current_name] = [line]
        elif current_name is not None:
            steps[current_name].append(line)
    return {name: "\n".join(lines) for name, lines in steps.items()}


def test_composite_action_invokes_gate_script_and_exports_outputs() -> None:
    action_text = (REPO_ROOT / ".github/actions/bookkeeping-gate/action.yml").read_text(encoding="utf-8")
    assert "scripts/ci_bookkeeping_gate.py" in action_text
    assert "ALLOW_MARKDOWN: ${{ inputs.allow-markdown }}" in action_text
    assert '--allow-markdown "${ALLOW_MARKDOWN}"' in action_text
    assert "steps.gate.outputs.skip" in action_text
    assert "steps.gate.outputs.reason" in action_text


UNGATED_STEPS = frozenset(
    {
        "Bookkeeping-only PR gate",
        "CI timing gate (record)",
        "Upload CI timing record (main only)",
    }
)
PRETTIER_STEP = "Check markdown formatting with Prettier"


@pytest.mark.parametrize(
    ("workflow_rel", "job_id", "expected_check_name", "extra_ungated_steps", "allow_markdown"),
    [
        (
            ".github/workflows/test-unit.yml",
            "unit",
            "unit (${{ matrix.os }})",
            ("Checkout code", "macOS gate decision"),
            True,
        ),
        (
            ".github/workflows/test-integration.yml",
            "integration",
            "integration (${{ matrix.os }})",
            ("Checkout code",),
            True,
        ),
        (
            ".github/workflows/test-hygiene.yml",
            "hygiene",
            "hygiene (${{ matrix.os }})",
            ("Checkout code", PRETTIER_STEP),
            False,
        ),
        (
            ".github/workflows/make.yml",
            "make",
            "make (${{ matrix.os }})",
            ("Checkout code", "macOS gate decision"),
            True,
        ),
        (".github/workflows/docker-build.yml", "docker-build", "docker-build", ("Checkout repository",), True),
    ],
)
def test_workflows_wire_bookkeeping_gate_and_permissions(
    workflow_rel: str,
    job_id: str,
    expected_check_name: str,
    extra_ungated_steps: tuple[str, ...],
    allow_markdown: bool,
) -> None:
    text = (REPO_ROOT / workflow_rel).read_text(encoding="utf-8")
    assert "checks: read" in text
    jobs = _extract_job_blocks(text)
    steps = _extract_step_blocks(jobs[job_id])
    gate_block = steps["Bookkeeping-only PR gate"]
    assert "id: bookkeeping_gate" in gate_block
    assert "uses: ./.github/actions/bookkeeping-gate" in gate_block
    assert f"check-name: {expected_check_name}" in gate_block
    markdown_inputs = [line.strip() for line in gate_block.splitlines() if "allow-markdown" in line]
    assert markdown_inputs == ([] if allow_markdown else ['allow-markdown: "false"'])
    ungated = {name for name, block in steps.items() if SKIP_CONDITION not in block}
    assert ungated == UNGATED_STEPS | set(extra_ungated_steps)
    assert list(steps)[:2] == [extra_ungated_steps[0], "Bookkeeping-only PR gate"]


MACOS_WORKFLOW_JOBS = [
    (".github/workflows/make.yml", "make"),
    (".github/workflows/test-unit.yml", "unit"),
]


@pytest.mark.parametrize(("workflow_rel", "job_id"), MACOS_WORKFLOW_JOBS)
def test_macos_workflows_wire_ubuntu_gate_job_and_runner_redirect(workflow_rel: str, job_id: str) -> None:
    text = (REPO_ROOT / workflow_rel).read_text(encoding="utf-8")
    jobs = _extract_job_blocks(text)
    assert "gate" in jobs
    gate_job = jobs["gate"]
    assert "name: macOS gate" in gate_job
    assert "runs-on: ubuntu-latest" in gate_job
    permissions = gate_job.split("permissions:\n", 1)[1].split("outputs:", 1)[0]
    assert [line.strip() for line in permissions.splitlines() if line.strip()] == [
        "contents: read",
        "pull-requests: read",
    ]
    assert "skip: ${{ steps.legs_skipped.outcome == 'success' || steps.group_head.outputs.skip == 'true' }}" in gate_job
    gate_steps = _extract_step_blocks(gate_job)
    assert list(gate_steps) == ["macOS legs skipped", "Checkout group head script", "macOS group head check"]
    skipped_step = gate_steps["macOS legs skipped"]
    assert "id: legs_skipped" in skipped_step
    assert MACOS_EVENT_CONDITION in skipped_step
    assert "uses:" not in skipped_step
    assert "bookkeeping" not in gate_job
    assert [name for name, block in gate_steps.items() if "actions/checkout" in block] == ["Checkout group head script"]

    matrix_job = jobs[job_id]
    assert "needs: gate" in matrix_job
    assert "if: ${{ !cancelled() }}" in matrix_job
    expected_runs_on = (
        "runs-on: ${{ matrix.os == 'macos-latest' && needs.gate.outputs.skip == 'true' "
        "&& 'ubuntu-latest' || matrix.os }}"
    )
    assert expected_runs_on in matrix_job
    matrix_steps = _extract_step_blocks(matrix_job)
    macos_gate_step = matrix_steps["macOS gate decision"]
    assert "id: macos_gate" in macos_gate_step
    assert (
        "MACOS_LEG_SKIPPED: ${{ matrix.os == 'macos-latest' && needs.gate.outputs.skip == 'true' }}" in macos_gate_step
    )
    assert "skip=${MACOS_LEG_SKIPPED}" in macos_gate_step
    exempt = {"Bookkeeping-only PR gate", "Checkout code", "macOS gate decision"}
    for name, block in matrix_steps.items():
        if name not in exempt:
            assert MACOS_SKIP_CONDITION in block
            if name not in UNGATED_STEPS:
                assert SKIP_CONDITION in block


@pytest.mark.parametrize(("workflow_rel", "job_id"), MACOS_WORKFLOW_JOBS)
def test_macos_leg_never_records_or_uploads_timing_when_redirected(workflow_rel: str, job_id: str) -> None:
    text = (REPO_ROOT / workflow_rel).read_text(encoding="utf-8")
    steps = _extract_step_blocks(_extract_job_blocks(text)[job_id])
    assert (
        "if: success() && github.event_name != 'pull_request' && steps.macos_gate.outputs.skip != 'true'"
        in steps["CI timing gate (record)"]
    )
    upload_step = steps["Upload CI timing record (main only)"]
    for clause in ("github.event_name == 'push'", "github.ref == 'refs/heads/main'", MACOS_SKIP_CONDITION):
        assert clause in upload_step
