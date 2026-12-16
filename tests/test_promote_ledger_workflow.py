from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

from scripts.check_ledger_rows_append_only import check_ledger_rows_append_only
from tests.test_repo_self_doc import _find_yaml_comment_violations

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_REL_PATH = ".github/workflows/promote-ledger.yml"
WORKFLOW_PATH = REPO_ROOT / WORKFLOW_REL_PATH

BOT_BRANCH = "holon-ledger-promote/run-42-1"
TOKEN_IF = "env.HOLON_LEDGER_BOT_TOKEN != ''"
NO_OPEN_PROMOTION_IF = "steps.open-promotion.outputs.open == 'false'"
GH_TOKEN_ENV = "${{ env.HOLON_LEDGER_BOT_TOKEN }}"

GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "Test Runner",
    "GIT_AUTHOR_EMAIL": "test-runner@example.com",
    "GIT_COMMITTER_NAME": "Test Runner",
    "GIT_COMMITTER_EMAIL": "test-runner@example.com",
}


def _load_workflow() -> dict[str, Any]:
    parser = YAML(typ="safe")
    loaded = parser.load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _step_by_id(workflow: dict[str, Any], step_id: str) -> dict[str, Any]:
    steps: list[dict[str, Any]] = workflow["jobs"]["promote-ledger"]["steps"]
    for step in steps:
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"Step id {step_id!r} not found in workflow")


def _run_step_script(
    script: str,
    cwd: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(GIT_IDENTITY_ENV)
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _init_temp_git_repo(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    bare.mkdir()
    repo.mkdir()

    _git(bare, "init", "--bare", "-b", "main")
    _git(repo, "init", "-b", "main")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "config", "user.name", "Test Runner")
    _git(repo, "config", "user.email", "test-runner@example.com")

    ledger_dir = repo / "holon-knowledge" / "ledger"
    ledger_dir.mkdir(parents=True)
    (ledger_dir / "intents.jsonl").write_bytes(b'{"id":  "I-1", "label": "caf\xc3\xa9"}\n')
    (ledger_dir / "plans.jsonl").write_bytes(b'{"id": "P-1", "note": "no-trailing-nl"}')
    (ledger_dir / "executions.jsonl").write_bytes(b'{"id": "E-1", "status": "ok"}\n')
    (repo / "README.md").write_text("initial\n", encoding="utf-8")

    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "initial commit")
    _git(repo, "push", "origin", "main")
    return repo, bare


def _fake_gh(tmp_path: Path, heads: str = "") -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(
        '#!/usr/bin/env bash\nargs="$*"\nprintf \'%s\\n\' "${args//$\'\\n\'/ }" >> "${GH_CALLS}"\n'
        'if [ "${1:-}" = pr ] && [ "${2:-}" = list ]; then printf \'%s\\n\' "${GH_HEADS}"; fi\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    return {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_CALLS": str(tmp_path / "gh_calls.log"),
        "GH_HEADS": heads,
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_RUN_ID": "42",
        "HOLON_LEDGER_BOT_TOKEN": "test-token",
    }


def _gh_calls(env: dict[str, str]) -> list[str]:
    calls = Path(env["GH_CALLS"])
    return calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


def _remote_branch_exists(bare: Path, branch: str) -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=bare,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def test_workflow_triggers_and_guards() -> None:
    raw_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    workflow = _load_workflow()
    triggers = workflow["on"]

    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert isinstance(triggers["schedule"], list)
    assert isinstance(triggers["schedule"][0]["cron"], str)
    assert triggers["workflow_dispatch"]["inputs"]["force"]["type"] == "boolean"

    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert workflow["permissions"] == {"contents": "read"}

    job = workflow["jobs"]["promote-ledger"]
    assert "if" not in job
    assert job["env"] == {"HOLON_LEDGER_BOT_TOKEN": "${{ secrets.HOLON_LEDGER_BOT_TOKEN }}"}
    for step in job["steps"]:
        assert all("secrets." not in str(value) for value in step.get("env", {}).values())
    for step_id in ("open-promotion", "promotion-pr"):
        assert _step_by_id(workflow, step_id)["env"]["GH_TOKEN"] == GH_TOKEN_ENV
    assert _step_by_id(workflow, "open-promotion")["if"] == TOKEN_IF
    for step_id in ("promote", "promotion-pr"):
        condition = _step_by_id(workflow, step_id)["if"]
        assert TOKEN_IF in condition
        assert NO_OPEN_PROMOTION_IF in condition
    for forbidden in ("HEAD:main", "gh pr merge", "--auto", "contents: write"):
        assert forbidden not in raw_text

    timing_steps = [step for step in job["steps"] if step.get("uses") == "./.github/actions/ci-timing-gate"]
    assert [step["with"]["phase"] for step in timing_steps] == ["start", "check"]
    assert timing_steps[1]["if"] == "always()"
    assert timing_steps[1]["with"]["max-seconds"] == "300"


def test_workflow_has_no_yaml_comments() -> None:
    source = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert _find_yaml_comment_violations(source, WORKFLOW_REL_PATH) == []


def test_missing_token_emits_warning_when_pending_fragments_exist(tmp_path: Path) -> None:
    workflow = _load_workflow()
    script = _step_by_id(workflow, "missing-token")["run"]
    summary_file = tmp_path / "summary.md"

    for category in ("intents", "plans", "executions"):
        pending_dir = tmp_path / "holon-knowledge" / "ledger" / "pending" / category
        pending_dir.mkdir(parents=True)
        (pending_dir / f"{category}-1.jsonl").write_text('{"id": "1"}\n', encoding="utf-8")

    result = _run_step_script(
        script,
        cwd=tmp_path,
        extra_env={
            "HOLON_LEDGER_BOT_TOKEN": "",
            "GITHUB_STEP_SUMMARY": str(summary_file),
        },
    )

    assert result.returncode == 0, result.stderr
    assert "::warning::" in result.stdout
    assert "3 pending ledger" in result.stdout
    assert "::notice::" not in result.stdout
    assert "post-merge promotion pull request" in result.stdout
    assert "optional fallback" in result.stdout
    assert "HOLON_LEDGER_BOT_TOKEN" in result.stdout
    assert "remain unpromoted" not in result.stdout
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "3" in summary_text
    assert "HOLON_LEDGER_BOT_TOKEN" in summary_text
    assert "post-merge promotion pull request" in summary_text
    assert "optional fallback" in summary_text
    assert "remain unpromoted" not in summary_text
    assert "Unpromoted" not in summary_text


def test_missing_token_emits_notice_when_no_pending_fragments(tmp_path: Path) -> None:
    workflow = _load_workflow()
    script = _step_by_id(workflow, "missing-token")["run"]
    summary_file = tmp_path / "summary.md"
    (tmp_path / "holon-knowledge" / "ledger" / "pending").mkdir(parents=True)

    result = _run_step_script(
        script,
        cwd=tmp_path,
        extra_env={
            "HOLON_LEDGER_BOT_TOKEN": "",
            "GITHUB_STEP_SUMMARY": str(summary_file),
        },
    )

    assert result.returncode == 0, result.stderr
    assert "::notice::" in result.stdout
    assert "0 pending ledger" in result.stdout
    assert "::warning::" not in result.stdout
    assert "post-merge promotion pull request" in result.stdout
    assert "optional fallback" in result.stdout
    assert "HOLON_LEDGER_BOT_TOKEN" in result.stdout
    assert "remain unpromoted" not in result.stdout
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "0" in summary_text
    assert "HOLON_LEDGER_BOT_TOKEN" in summary_text
    assert "post-merge promotion pull request" in summary_text
    assert "optional fallback" in summary_text
    assert "remain unpromoted" not in summary_text
    assert "Unpromoted" not in summary_text


@pytest.mark.parametrize("heads", ["holon-ledger-promote/run-7", "feature/x\nholon-ledger-promote/run-7"])
def test_open_promotion_detects_open_pull_request(tmp_path: Path, heads: str) -> None:
    script = _step_by_id(_load_workflow(), "open-promotion")["run"]
    env = _fake_gh(tmp_path, heads)

    result = _run_step_script(script, cwd=tmp_path, extra_env=env)

    assert result.returncode == 0, result.stderr
    assert Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8") == "open=true\n"
    assert "::notice::" in result.stdout
    calls = _gh_calls(env)
    assert len(calls) == 1
    assert calls[0].startswith("pr list")
    assert "--base main" in calls[0]
    assert "--limit 1000" in calls[0]


@pytest.mark.parametrize("heads", ["", "feature/holon-ledger-promote/x"])
def test_open_promotion_ignores_prefix_later_in_head_name(tmp_path: Path, heads: str) -> None:
    script = _step_by_id(_load_workflow(), "open-promotion")["run"]
    env = _fake_gh(tmp_path, heads)

    result = _run_step_script(script, cwd=tmp_path, extra_env=env)

    assert result.returncode == 0, result.stderr
    assert Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8") == "open=false\n"
    assert "::notice::" not in result.stdout


def test_promotion_opens_pull_request_without_touching_main(tmp_path: Path) -> None:
    workflow = _load_workflow()
    promote_script = _step_by_id(workflow, "promote")["run"]
    pr_script = _step_by_id(workflow, "promotion-pr")["run"]

    repo, bare = _init_temp_git_repo(tmp_path)
    ledger_dir = repo / "holon-knowledge" / "ledger"
    original_bytes = {
        category: (ledger_dir / f"{category}.jsonl").read_bytes() for category in ("intents", "plans", "executions")
    }

    pending_payloads = {
        "intents": (
            b'{"id":  "I-1", "label": "caf\xc3\xa9"}\n{"id": "I-2", "label": "new"}\n{"id": "I-2", "label": "new"}\n'
            b'  {"id": "I-4"}  \r\n'
        ),
        "plans": b'{"id": "P-1", "note": "no-trailing-nl"}\n{"id": "P-2"}\n',
        "executions": b'{"id": "E-2", "status": "ok"}\r\n\r{"id": "E-3"}\r',
    }
    for category, payload in pending_payloads.items():
        pending_dir = ledger_dir / "pending" / category
        pending_dir.mkdir(parents=True)
        (pending_dir / "frag-1.jsonl").write_bytes(payload)

    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "add pending fragments")
    _git(repo, "push", "origin", "main")
    main_before = _git(bare, "rev-parse", "refs/heads/main").stdout.strip()

    env = _fake_gh(tmp_path)
    summary_file = tmp_path / "summary.md"
    promote_result = _run_step_script(
        promote_script,
        cwd=repo,
        extra_env={**env, "FORCE_PROMOTE": "false", "GITHUB_STEP_SUMMARY": str(summary_file)},
    )
    assert promote_result.returncode == 0, promote_result.stderr
    outputs = Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8").splitlines()
    assert outputs == ["fragments=3", "rows=5", "duplicates=3"]

    pr_env = {**env, "PROMOTED_FRAGMENTS": "3", "PROMOTED_ROWS": "5", "SKIPPED_DUPLICATES": "3"}
    pr_result = _run_step_script(pr_script, cwd=repo, extra_env=pr_env)
    assert pr_result.returncode == 0, pr_result.stderr

    assert _git(bare, "rev-parse", "refs/heads/main").stdout.strip() == main_before
    assert _remote_branch_exists(bare, BOT_BRANCH)
    assert _git(bare, "log", "-1", "--pretty=%s", BOT_BRANCH).stdout.strip() == (
        "chore(ledger): promote pending fragments [ledger-promote]"
    )
    assert _git(bare, "log", "-1", "--pretty=%an", BOT_BRANCH).stdout.strip() == "holon-ledger-bot"
    changed_paths = [
        line for line in _git(bare, "diff", "--name-only", main_before, BOT_BRANCH).stdout.splitlines() if line
    ]
    assert changed_paths
    assert all(path.startswith("holon-knowledge/ledger/") for path in changed_paths)

    pr_calls = [call for call in _gh_calls(env) if call.startswith("pr create")]
    assert len(pr_calls) == 1
    assert "--base main" in pr_calls[0]
    assert f"--head {BOT_BRANCH}" in pr_calls[0]
    assert "--repo owner/repo" in pr_calls[0]
    assert "3 pending ledger fragment(s): 5 row(s) appended, 3 duplicate(s) skipped" in pr_calls[0]
    assert "appended verbatim to `holon-knowledge/ledger/<ledger>.jsonl`" in pr_calls[0]
    assert "This workflow never merges; a maintainer merges it through the normal checks." in pr_calls[0]

    for category, original in original_bytes.items():
        assert (ledger_dir / f"{category}.jsonl").read_bytes().startswith(original)
        assert list((ledger_dir / "pending" / category).glob("*.jsonl")) == []

    assert (ledger_dir / "intents.jsonl").read_bytes().splitlines() == [
        b'{"id":  "I-1", "label": "caf\xc3\xa9"}',
        b'{"id": "I-2", "label": "new"}',
        b'  {"id": "I-4"}  ',
    ]
    assert (ledger_dir / "plans.jsonl").read_bytes().splitlines() == [
        b'{"id": "P-1", "note": "no-trailing-nl"}',
        b'{"id": "P-2"}',
    ]
    assert (ledger_dir / "executions.jsonl").read_bytes().splitlines() == [
        b'{"id": "E-1", "status": "ok"}',
        b'{"id": "E-2", "status": "ok"}',
        b'{"id": "E-3"}',
    ]

    _git(repo, "fetch", "origin")
    assert check_ledger_rows_append_only(repo, "origin/main", f"origin/{BOT_BRANCH}") == []


def test_promotion_pr_without_changes_opens_nothing(tmp_path: Path) -> None:
    pr_script = _step_by_id(_load_workflow(), "promotion-pr")["run"]
    repo, bare = _init_temp_git_repo(tmp_path)
    env = _fake_gh(tmp_path)

    result = _run_step_script(pr_script, cwd=repo, extra_env=env)

    assert result.returncode == 0, result.stderr
    assert "::notice::" in result.stdout
    assert not _remote_branch_exists(bare, BOT_BRANCH)
    assert _gh_calls(env) == []


def test_commit_guard_rejects_changes_outside_ledger(tmp_path: Path) -> None:
    pr_script = _step_by_id(_load_workflow(), "promotion-pr")["run"]
    repo, bare = _init_temp_git_repo(tmp_path)
    env = _fake_gh(tmp_path)

    head_before = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "README.md").write_text("unauthorized change\n", encoding="utf-8")

    result = _run_step_script(pr_script, cwd=repo, extra_env=env)

    assert result.returncode != 0
    assert "::error::" in result.stdout
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == head_before
    assert not _remote_branch_exists(bare, BOT_BRANCH)
    assert _gh_calls(env) == []


def test_promotion_keeps_pending_fragments_on_parse_error(tmp_path: Path) -> None:
    workflow = _load_workflow()
    promote_script = _step_by_id(workflow, "promote")["run"]
    repo, _bare = _init_temp_git_repo(tmp_path)
    ledger_dir = repo / "holon-knowledge" / "ledger"
    original_intents = (ledger_dir / "intents.jsonl").read_bytes()

    pending_dir = ledger_dir / "pending" / "intents"
    pending_dir.mkdir(parents=True)
    first_fragment = pending_dir / "01-valid.jsonl"
    second_fragment = pending_dir / "02-invalid.jsonl"
    first_fragment.write_bytes(b'{"id": "I-2"}\n')
    second_fragment.write_bytes(b"not-valid-json\n")

    result = _run_step_script(
        promote_script,
        cwd=repo,
        extra_env={"HOLON_LEDGER_BOT_TOKEN": "test-token", "FORCE_PROMOTE": "false"},
    )

    assert result.returncode != 0
    assert first_fragment.exists()
    assert second_fragment.exists()
    assert (ledger_dir / "intents.jsonl").read_bytes() == original_intents


def test_commit_guard_allows_non_ascii_ledger_paths(tmp_path: Path) -> None:
    workflow = _load_workflow()
    promote_script = _step_by_id(workflow, "promote")["run"]
    pr_script = _step_by_id(workflow, "promotion-pr")["run"]
    repo, bare = _init_temp_git_repo(tmp_path)
    env = _fake_gh(tmp_path)
    ledger_dir = repo / "holon-knowledge" / "ledger"

    pending_dir = ledger_dir / "pending" / "intents"
    pending_dir.mkdir(parents=True)
    (pending_dir / "café fragment.jsonl").write_bytes(b'{"id": "I-3"}\n')

    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "add non-ascii pending fragment")
    _git(repo, "push", "origin", "main")

    promote_result = _run_step_script(promote_script, cwd=repo, extra_env={**env, "FORCE_PROMOTE": "false"})
    assert promote_result.returncode == 0, promote_result.stderr

    pr_result = _run_step_script(pr_script, cwd=repo, extra_env=env)
    assert pr_result.returncode == 0, pr_result.stderr
    assert list(pending_dir.glob("*.jsonl")) == []
    assert _remote_branch_exists(bare, BOT_BRANCH)
    assert len([call for call in _gh_calls(env) if call.startswith("pr create")]) == 1
