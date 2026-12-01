#!/usr/bin/env python3
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

CONFIG_PATH = "holon-config/hygiene/module_budgets.json"
LABEL = "module-budget-change"
INSTRUCTION_FIELD = "module_budget_change"
INTENT_PATHS = ("holon-knowledge/ledger/intents.jsonl", "holon-knowledge/ledger/pending/intents/*.jsonl")
API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
USER_AGENT = "holon-coherence-module-budget-label-actor"
PAGE_SIZE = 100
MAX_PAGES = 50
HTTP_TIMEOUT_S = 15
REPO_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


class LabelActorError(RuntimeError):
    pass


def _git(*args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(["git", *args], check=False, capture_output=True, text=True)
    except OSError:
        return None


def config_changed(base: str, head: str) -> bool:
    result = _git("diff", "--name-only", f"{base}...{head}", "--", CONFIG_PATH)
    if result is None or result.returncode != 0:
        return True
    return CONFIG_PATH in result.stdout.splitlines()


def added_intent_rows(base: str, head: str) -> list[dict[str, Any]]:
    result = _git("diff", "--unified=0", "--no-color", f"{base}...{head}", "--", *INTENT_PATHS)
    if result is None or result.returncode != 0:
        raise LabelActorError("git diff of intent ledgers failed")
    rows: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        try:
            row = json.loads(line[1:])
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def has_budget_instruction(rows: list[dict[str, Any]]) -> bool:
    return any(isinstance(row.get(INSTRUCTION_FIELD), str) and row[INSTRUCTION_FIELD].strip() for row in rows)


def _api_url() -> str:
    return os.environ.get("GITHUB_API_URL") or API_URL


def _request(url: str, token: str, opener: Any) -> Any:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    path = urllib.parse.urlsplit(url).path
    try:
        with opener.open(request, timeout=HTTP_TIMEOUT_S) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise LabelActorError(f"GitHub API {path} returned HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError, TimeoutError) as exc:
        raise LabelActorError(f"GitHub API {path} request failed ({type(exc).__name__})") from None


def list_issue_events(repo: str, pr: int, token: str, opener: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{_api_url()}/repos/{repo}/issues/{pr}/events?per_page={PAGE_SIZE}&page={page}"
        payload = _request(url, token, opener)
        if not isinstance(payload, list) or not all(isinstance(event, dict) for event in payload):
            raise LabelActorError(f"unexpected issue events payload on page {page}")
        events.extend(payload)
        if len(payload) < PAGE_SIZE:
            return events
    raise LabelActorError(f"issue events exceed {MAX_PAGES} pages")


def collaborator_permission(repo: str, login: str, token: str, opener: Any) -> str:
    url = f"{_api_url()}/repos/{repo}/collaborators/{urllib.parse.quote(login, safe='')}/permission"
    payload = _request(url, token, opener)
    permission = payload.get("permission") if isinstance(payload, dict) else None
    if not isinstance(permission, str):
        raise LabelActorError(f"unexpected collaborator permission payload for {login}")
    return permission


def last_label_event(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    last: dict[str, Any] | None = None
    for event in events:
        label = event.get("label")
        if event.get("event") in ("labeled", "unlabeled") and isinstance(label, dict) and label.get("name") == LABEL:
            last = event
    return last if last is not None and last.get("event") == "labeled" else None


def authorise(event: dict[str, Any], repo: str, token: str, opener: Any) -> str | None:
    actor = event.get("actor")
    if not isinstance(actor, dict) or actor.get("type") != "User":
        return f"'{LABEL}' label was not applied by a User account"
    login = actor.get("login")
    if not isinstance(login, str) or not login.strip():
        return f"'{LABEL}' label actor has no login"
    permission = collaborator_permission(repo, login, token, opener)
    if permission != "admin":
        return f"'{LABEL}' label applied by {login} with '{permission}' permission; admin required"
    return None


def _verify(args: argparse.Namespace, token: str, opener: Any) -> str:
    if not REPO_PATTERN.fullmatch(args.repo) or args.pr <= 0:
        raise LabelActorError("invalid --repo or --pr")
    if not has_budget_instruction(added_intent_rows(args.base, args.head)):
        raise LabelActorError(f"no added intent row carries a non-empty {INSTRUCTION_FIELD} field")
    event = last_label_event(list_issue_events(args.repo, args.pr, token, opener))
    if event is None:
        raise LabelActorError(f"'{LABEL}' label is not currently applied to PR #{args.pr}")
    error = authorise(event, args.repo, token, opener)
    if error is not None:
        raise LabelActorError(error)
    return str(event["actor"]["login"])


def main(argv: list[str] | None = None, opener: Any = None) -> int:
    parser = argparse.ArgumentParser(description="Require an admin-applied label for module budget config changes.")
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    if not config_changed(args.base, args.head):
        print(f"{CONFIG_PATH} unchanged; no label check needed")
        return 0
    token = os.environ.get("GITHUB_TOKEN", "")
    try:
        if not token:
            raise LabelActorError(f"GITHUB_TOKEN is required to verify the '{LABEL}' label")
        login = _verify(args, token, opener or urllib.request.build_opener())
    except LabelActorError as exc:
        print(f"ERROR: {CONFIG_PATH} changed without authorisation: {exc}", file=sys.stderr)
        return 1
    print(f"{CONFIG_PATH} change authorised by admin {login} via '{LABEL}' label")
    return 0


if __name__ == "__main__":
    sys.exit(main())
