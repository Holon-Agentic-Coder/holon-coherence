from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from scripts.ci_bookkeeping_api import (
        CheckRunInfo,
        GitHubApiError,
        GitHubBookkeepingClient,
    )
except ModuleNotFoundError:
    from ci_bookkeeping_api import (
        CheckRunInfo,
        GitHubApiError,
        GitHubBookkeepingClient,
    )

MARKDOWN_ROOTS = frozenset({"plans", "executions"})
LEDGER_ROOT = ("holon-knowledge", "ledger")
LEDGER_NAMES = frozenset({"intents", "plans", "executions"})
SKIPPABLE_FILE_STATUSES = frozenset({"added", "modified"})
BASE_CONTAINED_STATUSES = frozenset({"ahead", "identical"})
MAX_COMPARE_FILES = 300
DEFAULT_API_URL = "https://api.github.com"


@dataclass(frozen=True)
class GateDecision:
    skip: bool
    reason: str


def _is_ledger_path(parts: list[str]) -> bool:
    if tuple(parts[:2]) != LEDGER_ROOT or not parts[-1].endswith(".jsonl"):
        return False
    if len(parts) == 3:
        return parts[2].removesuffix(".jsonl") in LEDGER_NAMES
    return len(parts) == 5 and parts[2] == "pending" and parts[3] in LEDGER_NAMES


def is_bookkeeping_path(path: str, allow_markdown: bool = True) -> bool:
    parts = path.split("/")
    if "\\" in path or any(not part or part.startswith(".") for part in parts):
        return False
    if parts[0] in MARKDOWN_ROOTS:
        return allow_markdown and len(parts) > 1 and path.endswith(".md")
    return _is_ledger_path(parts)


def all_bookkeeping_files(files: tuple[tuple[str, str], ...], allow_markdown: bool = True) -> bool:
    if not files or len(files) >= MAX_COMPARE_FILES:
        return False
    return all(
        status in SKIPPABLE_FILE_STATUSES and is_bookkeeping_path(filename, allow_markdown)
        for filename, status in files
    )


def _all_runs_green(runs: tuple[CheckRunInfo, ...], check_name: str) -> bool:
    named = [run for run in runs if run.name == check_name]
    return bool(named) and all(run.status == "completed" and run.conclusion == "success" for run in named)


def _base_sha(event: Mapping[str, Any]) -> str:
    pull_request = event.get("pull_request")
    base = pull_request.get("base") if isinstance(pull_request, dict) else None
    sha = base.get("sha") if isinstance(base, dict) else None
    return sha if isinstance(sha, str) else ""


def _check_commit_range(
    client: Any, base_sha: str, before: str, after: str, allow_markdown: bool
) -> GateDecision | None:
    compare = client.compare_commits(before, after)
    if compare.status != "ahead":
        return GateDecision(False, f"compare status is {compare.status}, not ahead")
    if not all_bookkeeping_files(compare.files, allow_markdown):
        return GateDecision(False, "diff includes non-bookkeeping or truncated files")
    base_status = client.compare_commits(base_sha, before).status
    if base_status not in BASE_CONTAINED_STATUSES:
        return GateDecision(False, f"base {base_sha[:12]} is not contained in {before[:12]} ({base_status})")
    return None


def _evaluate_synchronize_event(
    event: Mapping[str, Any], client: Any, check_name: str, allow_markdown: bool
) -> GateDecision:
    before = event.get("before", "")
    after = event.get("after", "")
    if not isinstance(before, str) or not isinstance(after, str) or not before or not after or before == after:
        return GateDecision(False, "missing or identical before/after sha")
    base_sha = _base_sha(event)
    if not base_sha:
        return GateDecision(False, "missing pull_request base sha")
    blocked = _check_commit_range(client, base_sha, before, after, allow_markdown)
    if blocked is not None:
        return blocked
    if not _all_runs_green(client.list_check_runs(before, check_name), check_name):
        return GateDecision(False, f"check-runs for {check_name} on {before[:12]} are not all green")
    return GateDecision(True, f"bookkeeping-only diff on green {before[:12]}")


def _check_gate_preconditions(env: Mapping[str, str], check_name: str) -> GateDecision | None:
    if env.get("GITHUB_EVENT_NAME") != "pull_request":
        return GateDecision(False, f"non-pull_request event: {env.get('GITHUB_EVENT_NAME', 'unknown')}")
    if env.get("GITHUB_RUN_ATTEMPT") != "1":
        return GateDecision(False, f"re-run or unknown attempt: {env.get('GITHUB_RUN_ATTEMPT', 'unknown')}")
    if not check_name:
        return GateDecision(False, "missing check name")
    return None


def evaluate_gate(
    event: Mapping[str, Any],
    env: Mapping[str, str],
    client: Any,
    check_name: str,
    allow_markdown: bool = True,
) -> GateDecision:
    precondition = _check_gate_preconditions(env, check_name)
    if precondition is not None:
        return precondition
    action = event.get("action")
    if action != "synchronize":
        return GateDecision(False, f"unsupported pull_request action: {action}")
    try:
        return _evaluate_synchronize_event(event, client, check_name, allow_markdown)
    except GitHubApiError as exc:
        return GateDecision(False, f"github api error: {exc}")


def _write_outputs(decision: GateDecision, env: Mapping[str, str]) -> None:
    clean_reason = " ".join(decision.reason.replace("\r", " ").replace("\n", " ").split())
    skip_val = "true" if decision.skip else "false"
    output_path = env.get("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as handle:
            handle.write(f"skip={skip_val}\nreason={clean_reason}\n")
    print(f"::notice::Bookkeeping gate skip={skip_val} ({clean_reason})")


def _run_from_env(args: argparse.Namespace, env: Mapping[str, str]) -> GateDecision:
    event_path_str = args.event_path or env.get("GITHUB_EVENT_PATH", "")
    token = env.get("GITHUB_TOKEN", "")
    repo = env.get("GITHUB_REPOSITORY", "")
    if not event_path_str:
        return GateDecision(False, "missing GITHUB_EVENT_PATH")
    if not token:
        return GateDecision(False, "missing GITHUB_TOKEN")
    if not repo:
        return GateDecision(False, "missing GITHUB_REPOSITORY")
    event = json.loads(Path(event_path_str).read_text(encoding="utf-8"))
    if not isinstance(event, dict):
        return GateDecision(False, "event payload is not a JSON object")
    client = GitHubBookkeepingClient(
        api_url=env.get("GITHUB_API_URL", DEFAULT_API_URL),
        repo=repo,
        token=token,
    )
    return evaluate_gate(event, env, client, args.check_name, args.allow_markdown == "true")


def main(argv: list[str] | None = None, env: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-name", required=True)
    parser.add_argument("--event-path", default=None)
    parser.add_argument("--allow-markdown", choices=("true", "false"), default="true")
    args = parser.parse_args(argv)
    try:
        decision = _run_from_env(args, env)
    except (OSError, json.JSONDecodeError, GitHubApiError, KeyError, TypeError, ValueError) as exc:
        decision = GateDecision(False, f"gate error: {exc}")
    _write_outputs(decision, env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
