from __future__ import annotations

import email.message
import http.client
import io
import json
import random
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from scripts.ci_macos_group_head import (
    DEFAULT_GRAPHQL_URL,
    QUERY,
    TIMEOUT_SECONDS,
    Entry,
    decide,
    evaluate,
    fetch_merge_queue,
    main,
    parse_entries,
)
from tests.test_ci_bookkeeping_gate import _extract_job_blocks, _extract_step_blocks

REPO_ROOT = Path(__file__).resolve().parent.parent
HEAD = "c2"
MACOS_WORKFLOW_JOBS = [(".github/workflows/make.yml", "make"), (".github/workflows/test-unit.yml", "unit")]
MERGE_GROUP_CONDITION = "if: github.event_name == 'merge_group'"
SCRIPT_REL = "scripts/ci_macos_group_head.py"


def _node(position: object, state: object, oid: object) -> dict[str, Any]:
    return {"position": position, "state": state, "headCommit": {"oid": oid}}


def _listing(*nodes: object, total: object = None) -> dict[str, Any]:
    count = len(nodes) if total is None else total
    entries = {"totalCount": count, "nodes": list(nodes)}
    return {"data": {"repository": {"mergeQueue": {"entries": entries}}}}


NON_HEAD = _listing(_node(1, "AWAITING_CHECKS", "c1"), _node(2, "AWAITING_CHECKS", HEAD), _node(3, "MERGEABLE", "c3"))
HEAD_ONLY = _listing(_node(1, "MERGEABLE", "c1"), _node(2, "AWAITING_CHECKS", HEAD), _node(3, "QUEUED", "c3"))


class RecordingFetch:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[tuple[str, str, str, str, str]] = []

    def __call__(self, url: str, token: str, owner: str, name: str, branch: str) -> object:
        self.calls.append((url, token, owner, name, branch))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _env(tmp_path: Path, event: object = None, **overrides: str) -> dict[str, str]:
    payload = {"merge_group": {"head_sha": HEAD, "base_ref": "refs/heads/main"}} if event is None else event
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(payload), encoding="utf-8")
    env = {
        "GITHUB_EVENT_NAME": "merge_group",
        "GITHUB_EVENT_PATH": str(event_path),
        "GITHUB_TOKEN": "tok",
        "GITHUB_REPOSITORY": "acme/repo",
    }
    env.update(overrides)
    return env


def test_head_of_build_window_runs_macos() -> None:
    entries = [Entry(1, "MERGEABLE", "c1"), Entry(2, "AWAITING_CHECKS", HEAD)]
    assert decide(HEAD, entries) == (False, "head of the build window at position 2")


@pytest.mark.parametrize("state", ["AWAITING_CHECKS", "MERGEABLE", "UNMERGEABLE", "LOCKED"])
def test_entry_with_a_later_building_entry_skips_macos(state: str) -> None:
    skip, reason = decide(HEAD, [Entry(2, "AWAITING_CHECKS", HEAD), Entry(4, state, "c4")])
    assert skip is True
    assert reason == "entry at position 2 is not the head: position 4 is building"


def test_later_queued_and_earlier_building_entries_keep_macos() -> None:
    entries = [Entry(1, "AWAITING_CHECKS", "c1"), Entry(2, "AWAITING_CHECKS", HEAD), Entry(3, "QUEUED", "c3")]
    assert decide(HEAD, entries)[0] is False


def test_decision_ignores_listing_order() -> None:
    entries = [Entry(position, "AWAITING_CHECKS", f"c{position}") for position in range(1, 6)]
    shuffled = list(entries)
    random.Random(7).shuffle(shuffled)
    for entry in entries:
        assert decide(entry.oid, shuffled) == decide(entry.oid, entries)
    assert [decide(entry.oid, shuffled)[0] for entry in entries] == [True, True, True, True, False]


@pytest.mark.parametrize("entries", [[Entry(1, "AWAITING_CHECKS", "c1")], [Entry(1, "LOCKED", HEAD)] * 2])
def test_missing_or_duplicated_own_entry_keeps_macos(entries: list[Entry]) -> None:
    skip, reason = decide(HEAD, [*entries, Entry(9, "AWAITING_CHECKS", "c9")])
    assert skip is False
    assert reason.endswith(f"merge queue entries carry head {HEAD}")


def test_positive_lookup_skips_and_passes_repository_and_branch(tmp_path: Path) -> None:
    fetch = RecordingFetch(NON_HEAD)
    skip, reason = evaluate(_env(tmp_path), fetch)
    assert skip is True
    assert "position 3 is building" in reason
    assert fetch.calls == [(DEFAULT_GRAPHQL_URL, "tok", "acme", "repo", "main")]


def test_graphql_url_override_and_head_entry(tmp_path: Path) -> None:
    fetch = RecordingFetch(HEAD_ONLY)
    env = _env(tmp_path, GITHUB_GRAPHQL_URL="https://ghe.example/api/graphql")
    assert evaluate(env, fetch) == (False, "head of the build window at position 2")
    assert fetch.calls[0][0] == "https://ghe.example/api/graphql"


@pytest.mark.parametrize("event_name", ["push", "pull_request", "schedule", "workflow_dispatch", ""])
def test_other_events_keep_macos_without_lookup(tmp_path: Path, event_name: str) -> None:
    fetch = RecordingFetch(NON_HEAD)
    env = _env(tmp_path, GITHUB_EVENT_NAME=event_name, GITHUB_EVENT_PATH=str(tmp_path / "absent.json"))
    skip, reason = evaluate(env, fetch)
    assert skip is False
    assert reason.endswith("run: macOS runs without a merge queue lookup")
    assert fetch.calls == []


@pytest.mark.parametrize(
    "overrides",
    [{"GITHUB_TOKEN": ""}, {"GITHUB_REPOSITORY": ""}, {"GITHUB_REPOSITORY": "acme"}, {"GITHUB_REPOSITORY": "a/b/c"}],
)
def test_missing_credentials_or_repository_keep_macos(tmp_path: Path, overrides: dict[str, str]) -> None:
    fetch = RecordingFetch(NON_HEAD)
    skip, reason = evaluate(_env(tmp_path, **overrides), fetch)
    assert skip is False
    assert reason.endswith("macOS runs")
    assert fetch.calls == []


@pytest.mark.parametrize(
    "event",
    [
        {},
        {"merge_group": None},
        {"merge_group": "x"},
        {"merge_group": {"head_sha": 5, "base_ref": "refs/heads/main"}},
        {"merge_group": {"head_sha": "", "base_ref": "refs/heads/main"}},
        {"merge_group": {"base_ref": "refs/heads/main"}},
        {"merge_group": {"head_sha": HEAD}},
        {"merge_group": {"head_sha": HEAD, "base_ref": "main"}},
        {"merge_group": {"head_sha": HEAD, "base_ref": "refs/tags/v1"}},
        {"merge_group": {"head_sha": HEAD, "base_ref": "refs/heads/"}},
        [],
    ],
)
def test_malformed_event_keeps_macos_without_lookup(tmp_path: Path, event: object) -> None:
    fetch = RecordingFetch(NON_HEAD)
    skip, reason = evaluate(_env(tmp_path, event), fetch)
    assert (skip, fetch.calls) == (False, [])
    assert reason.startswith("merge queue lookup failed: ")


@pytest.mark.parametrize("event_path", ["", "absent.json", "not-json.json", "."])
def test_unreadable_event_keeps_macos_without_lookup(tmp_path: Path, event_path: str) -> None:
    (tmp_path / "not-json.json").write_text("{", encoding="utf-8")
    fetch = RecordingFetch(NON_HEAD)
    path = str(tmp_path / event_path) if event_path else ""
    skip, reason = evaluate(_env(tmp_path, GITHUB_EVENT_PATH=path), fetch)
    assert (skip, fetch.calls) == (False, [])
    assert reason.startswith("merge queue lookup failed: ")


def _malformed_responses() -> list[object]:
    nodes = NON_HEAD["data"]["repository"]["mergeQueue"]["entries"]["nodes"]
    return [
        {"errors": [{"message": "Resource not accessible by integration"}], "data": None},
        {"errors": "boom"},
        {"data": {"repository": None}},
        {"data": {"repository": {"mergeQueue": None}}},
        {"data": {"repository": {"mergeQueue": {"entries": {"totalCount": 0, "nodes": {}}}}}},
        _listing(*nodes, total=2),
        _listing(*nodes, total="3"),
        _listing(*nodes, total=True),
        _listing(*nodes[:2], {"position": 3, "state": "MERGEABLE"}),
        _listing(*nodes[:2], {"position": 3, "state": "MERGEABLE", "headCommit": None}),
        _listing(*nodes[:2], _node(True, "MERGEABLE", "c3")),
        _listing(*nodes[:2], {"position": "3", "state": "MERGEABLE", "headCommit": {"oid": "c3"}}),
        _listing(*nodes[:2], _node(3, 7, "c3")),
        _listing(*nodes[:2], _node(3, "MERGEABLE", 3)),
        _listing(*nodes[:2], "node"),
        [],
        "",
    ]


@pytest.mark.parametrize("response", _malformed_responses())
def test_malformed_response_keeps_macos(tmp_path: Path, response: object) -> None:
    fetch = RecordingFetch(response)
    skip, reason = evaluate(_env(tmp_path), fetch)
    assert skip is False
    assert reason.startswith("merge queue lookup failed: ")
    assert len(fetch.calls) == 1


def test_graphql_error_message_reaches_the_reason() -> None:
    with pytest.raises(ValueError, match="Resource not accessible by integration"):
        parse_entries(_malformed_responses()[0])


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("unreachable"),
        urllib.error.HTTPError(DEFAULT_GRAPHQL_URL, 403, "Forbidden", email.message.Message(), None),
        TimeoutError("timed out"),
        json.JSONDecodeError("Expecting value", "", 0),
        http.client.IncompleteRead(b'{"data"', 64),
    ],
)
def test_transport_failures_keep_macos(tmp_path: Path, error: Exception) -> None:
    skip, reason = evaluate(_env(tmp_path), RecordingFetch(error))
    assert skip is False
    assert reason.startswith("merge queue lookup failed: ")


def _fake_urlopen(
    body: bytes | Exception, captured: list[tuple[urllib.request.Request, float]]
) -> Callable[[urllib.request.Request, float], io.BytesIO]:
    def fake(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        captured.append((request, timeout))
        if isinstance(body, Exception):
            raise body
        return io.BytesIO(body)

    return fake


def test_fetch_posts_one_graphql_query(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[urllib.request.Request, float]] = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(json.dumps(NON_HEAD).encode(), captured))
    assert fetch_merge_queue("https://api.example/graphql", "tok", "acme", "repo", "main") == NON_HEAD
    [(request, timeout)] = captured
    assert (request.get_method(), request.full_url, timeout) == ("POST", "https://api.example/graphql", TIMEOUT_SECONDS)
    assert request.get_header("Authorization") == "Bearer tok"
    assert request.get_header("Content-type") == "application/json"
    assert isinstance(request.data, bytes)
    body = json.loads(request.data)
    assert body == {"query": QUERY, "variables": {"owner": "acme", "name": "repo", "branch": "main"}}
    for fragment in ("mergeQueue(branch: $branch)", "entries(first: 100)", "totalCount", "headCommit { oid }"):
        assert fragment in QUERY


def _run_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], body: bytes | Exception
) -> tuple[str, str]:
    output = tmp_path / "github_output"
    for key, value in _env(tmp_path, GITHUB_OUTPUT=str(output)).items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GITHUB_GRAPHQL_URL", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(body, []))
    main()
    return output.read_text(encoding="utf-8"), capsys.readouterr().out


def test_main_writes_skip_and_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    written, printed = _run_main(tmp_path, monkeypatch, capsys, json.dumps(NON_HEAD).encode())
    reason = "entry at position 2 is not the head: position 3 is building"
    assert written == f"skip=true\nreason={reason}\n"
    assert printed == f"::notice title=macOS group head::{reason}\n"


def test_main_collapses_multiline_errors_to_one_output_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    written, printed = _run_main(tmp_path, monkeypatch, capsys, urllib.error.URLError("line one\nskip=true"))
    lines = written.splitlines()
    assert len(lines) == 2
    assert lines[0] == "skip=false"
    assert lines[1].startswith("reason=merge queue lookup failed: ")
    assert lines[1].endswith("line one skip=true>")
    assert len(printed.splitlines()) == 1


def test_main_without_github_output_only_prints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    main()
    assert capsys.readouterr().out.startswith("::notice title=macOS group head::schedule run")


@pytest.mark.parametrize(("workflow_rel", "job_id"), MACOS_WORKFLOW_JOBS)
def test_gate_job_wires_group_head_check(workflow_rel: str, job_id: str) -> None:
    jobs = _extract_job_blocks((REPO_ROOT / workflow_rel).read_text(encoding="utf-8"))
    gate_job = jobs["gate"]
    permissions = gate_job.split("permissions:\n", 1)[1].split("outputs:", 1)[0]
    assert permissions.split() == ["contents:", "read", "pull-requests:", "read"]
    output = "skip: ${{ steps.legs_skipped.outcome == 'success' || steps.group_head.outputs.skip == 'true' }}"
    assert [line.strip() for line in gate_job.splitlines() if line.strip().startswith("skip:")] == [output]
    steps = _extract_step_blocks(gate_job)
    assert list(steps) == ["macOS legs skipped", "Checkout group head script", "macOS group head check"]
    checkout_uses = [line.strip() for line in steps["Checkout group head script"].splitlines() if "uses:" in line]
    matrix_uses = [
        line.strip() for line in _extract_step_blocks(jobs[job_id])["Checkout code"].splitlines() if "uses:" in line
    ]
    assert checkout_uses == matrix_uses
    checkout = steps["Checkout group head script"]
    for line in (MERGE_GROUP_CONDITION, f"sparse-checkout: {SCRIPT_REL}", "sparse-checkout-cone-mode: false"):
        assert line in checkout
    assert "persist-credentials: false" in checkout
    check = steps["macOS group head check"]
    for line in ("id: group_head", MERGE_GROUP_CONDITION, "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}"):
        assert line in check
    assert f"run: python3 {SCRIPT_REL}" in check
    assert (REPO_ROOT / SCRIPT_REL).is_file()
