from __future__ import annotations

import email.message
import io
import json
import os
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from scripts.check_module_budget_label_actor import CONFIG_PATH, LABEL, MAX_PAGES, PAGE_SIZE, main

REPO_ROOT = Path(__file__).resolve().parent.parent
TOKEN = "ghs_SENTINEL_TOKEN_123"
REPO = "org/repo"
PR = 7
API = "https://api.github.com"
INTENTS = "holon-knowledge/ledger/intents.jsonl"
EVENTS_PATH = f"/repos/{REPO}/issues/{PR}/events"
INSTRUCTION = {"id": "I-1", "module_budget_change": "Maintainer approved raising cli.py to 260 lines"}


class _Response(io.BytesIO):
    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class FakeOpener:
    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.requests: list[urllib.request.Request] = []

    def open(self, request: urllib.request.Request, timeout: float) -> _Response:
        self.requests.append(request)
        assert request.full_url in self.responses, f"unexpected URL {request.full_url}"
        answer = self.responses[request.full_url]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "error", email.message.Message(), None)
        return _Response(json.dumps(answer).encode("utf-8"))

    def urls(self) -> list[str]:
        return [request.full_url for request in self.requests]


def _events_url(page: int) -> str:
    return f"{API}{EVENTS_PATH}?per_page={PAGE_SIZE}&page={page}"


def _permission_url(login: str) -> str:
    return f"{API}/repos/{REPO}/collaborators/{login}/permission"


def _label_event(action: str = "labeled", login: str = "alice", actor_type: str = "User") -> dict[str, Any]:
    return {"event": action, "label": {"name": LABEL}, "actor": {"login": login, "type": actor_type}}


def _opener(events: list[dict[str, Any]] | Any, permissions: dict[str, Any] | None = None) -> FakeOpener:
    responses: dict[str, Any] = {_events_url(1): events}
    for login, permission in (permissions or {"alice": "admin"}).items():
        responses[_permission_url(login)] = permission if isinstance(permission, int) else {"permission": permission}
    return FakeOpener(responses)


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _write(repo: Path, rel_path: str, content: str) -> None:
    path = repo / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


HeadFactory = Callable[..., list[str]]


@pytest.fixture
def make_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HeadFactory:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _write(repo, CONFIG_PATH, json.dumps({"default_max_lines": 200}) + "\n")
    _write(repo, INTENTS, json.dumps({"id": "I-0"}) + "\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.delenv("GITHUB_API_URL", raising=False)

    def factory(
        config_change: bool = True, intent_lines: tuple[str, ...] = (), intent_path: str = INTENTS
    ) -> list[str]:
        _git(repo, "checkout", "-q", "-B", "feat/head", base)
        if config_change:
            _write(repo, CONFIG_PATH, json.dumps({"default_max_lines": 210}) + "\n")
        if intent_lines:
            existing = (repo / intent_path).read_text(encoding="utf-8") if (repo / intent_path).exists() else ""
            _write(repo, intent_path, existing + "".join(f"{line}\n" for line in intent_lines))
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "head")
        head = _git(repo, "rev-parse", "HEAD")
        return ["--pr", str(PR), "--repo", REPO, "--base", base, "--head", head]

    return factory


def _approved(make_head: HeadFactory, **kwargs: Any) -> list[str]:
    return make_head(intent_lines=(json.dumps(INSTRUCTION),), **kwargs)


def test_unchanged_config_exits_zero_without_token_or_requests(
    make_head: HeadFactory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = make_head(config_change=False, intent_lines=(json.dumps({"id": "I-2"}),))
    monkeypatch.delenv("GITHUB_TOKEN")
    opener = _opener([])
    assert main(argv, opener=opener) == 0
    assert opener.requests == []
    assert "unchanged; no label check needed" in capsys.readouterr().out


def test_git_failure_counts_as_changed_and_fails_closed(make_head: HeadFactory) -> None:
    argv = make_head(config_change=False)
    argv[argv.index("--base") + 1] = "0" * 40
    opener = _opener([_label_event()])
    assert main(argv, opener=opener) == 1
    assert opener.requests == []


def test_admin_user_label_with_instruction_passes(make_head: HeadFactory, capsys: pytest.CaptureFixture[str]) -> None:
    opener = _opener([_label_event()])
    assert main(_approved(make_head), opener=opener) == 0
    assert "authorised by admin alice" in capsys.readouterr().out
    assert opener.urls() == [_events_url(1), _permission_url("alice")]


def test_pending_intent_file_row_is_accepted(make_head: HeadFactory) -> None:
    argv = _approved(make_head, intent_path="holon-knowledge/ledger/pending/intents/I-1-budget.jsonl")
    assert main(argv, opener=_opener([_label_event()])) == 0


@pytest.mark.parametrize(
    ("events", "permissions"),
    [
        pytest.param([_label_event()], {"alice": "write"}, id="write-permission"),
        pytest.param([_label_event()], {"alice": "maintain"}, id="maintain-permission"),
        pytest.param([_label_event()], {"alice": 404}, id="permission-404"),
        pytest.param([_label_event()], {"alice": "ADMIN"}, id="admin-case-mismatch"),
        pytest.param([_label_event(login="ci[bot]", actor_type="Bot")], {}, id="bot-actor"),
        pytest.param([_label_event(login="acme", actor_type="Organization")], {}, id="organization-actor"),
        pytest.param([_label_event(login="")], {}, id="empty-login"),
        pytest.param([_label_event(), _label_event("unlabeled")], {}, id="label-removed"),
        pytest.param([], {}, id="no-label-event"),
        pytest.param([{"event": "labeled", "label": {"name": "other"}, "actor": {"login": "alice"}}], {}, id="other"),
        pytest.param({"events": []}, {}, id="events-not-a-list"),
        pytest.param(["labeled"], {}, id="event-not-a-dict"),
        pytest.param(500, {}, id="events-http-error"),
    ],
)
def test_unauthorised_label_states_fail_closed(
    make_head: HeadFactory, events: Any, permissions: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(_approved(make_head), opener=_opener(events, permissions or {"alice": "admin"})) == 1
    assert "ERROR:" in capsys.readouterr().err


def test_relabel_by_admin_after_removal_passes(make_head: HeadFactory) -> None:
    events = [_label_event(login="bob"), _label_event("unlabeled", login="bob"), _label_event()]
    opener = _opener(events, {"alice": "admin"})
    assert main(_approved(make_head), opener=opener) == 0
    assert opener.urls()[-1] == _permission_url("alice")


def test_last_labeled_event_decides_even_if_earlier_admin_applied(make_head: HeadFactory) -> None:
    events = [_label_event(), _label_event("unlabeled"), _label_event(login="bob")]
    assert main(_approved(make_head), opener=_opener(events, {"bob": "write"})) == 1


def test_label_on_second_page_is_found(make_head: HeadFactory) -> None:
    filler = [{"event": "commented", "actor": {"login": "x", "type": "User"}}] * PAGE_SIZE
    opener = _opener(filler)
    opener.responses[_events_url(2)] = [_label_event()]
    assert main(_approved(make_head), opener=opener) == 0
    assert opener.urls()[:2] == [_events_url(1), _events_url(2)]


def test_event_paging_has_a_ceiling(make_head: HeadFactory, capsys: pytest.CaptureFixture[str]) -> None:
    filler = [{"event": "commented"}] * PAGE_SIZE
    opener = FakeOpener({_events_url(page): filler for page in range(1, MAX_PAGES + 2)})
    assert main(_approved(make_head), opener=opener) == 1
    assert len(opener.requests) == MAX_PAGES
    assert f"exceed {MAX_PAGES} pages" in capsys.readouterr().err


def test_missing_token_with_changed_config_fails_without_requests(
    make_head: HeadFactory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _approved(make_head)
    monkeypatch.delenv("GITHUB_TOKEN")
    opener = _opener([_label_event()])
    assert main(argv, opener=opener) == 1
    assert opener.requests == []
    assert "GITHUB_TOKEN is required" in capsys.readouterr().err


@pytest.mark.parametrize(
    "intent_lines",
    [
        pytest.param((), id="no-intent-row"),
        pytest.param((json.dumps({"id": "I-1"}),), id="field-missing"),
        pytest.param((json.dumps({"id": "I-1", "module_budget_change": ""}),), id="empty"),
        pytest.param((json.dumps({"id": "I-1", "module_budget_change": "   "}),), id="blank"),
        pytest.param((json.dumps({"id": "I-1", "module_budget_change": True}),), id="non-string"),
        pytest.param(('{"module_budget_change": "approved"',), id="invalid-json"),
    ],
)
def test_missing_maintainer_instruction_fails_despite_admin_label(
    make_head: HeadFactory, intent_lines: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    opener = _opener([_label_event()])
    assert main(make_head(intent_lines=intent_lines), opener=opener) == 1
    assert "module_budget_change" in capsys.readouterr().err
    assert opener.requests == []


def test_invalid_repo_argument_fails_closed(make_head: HeadFactory) -> None:
    argv = _approved(make_head)
    argv[argv.index("--repo") + 1] = "org/repo/../other"
    opener = _opener([_label_event()])
    assert main(argv, opener=opener) == 1
    assert opener.requests == []


@pytest.mark.parametrize(
    ("events", "permissions", "expected"),
    [
        ([_label_event()], {"alice": "admin"}, 0),
        ([_label_event()], {"alice": "write"}, 1),
        ([_label_event()], {"alice": 404}, 1),
        (500, {}, 1),
    ],
)
def test_token_never_printed_and_only_sent_unredirected(
    make_head: HeadFactory,
    capsys: pytest.CaptureFixture[str],
    events: Any,
    permissions: dict[str, Any],
    expected: int,
) -> None:
    opener = _opener(events, permissions or {"alice": "admin"})
    assert main(_approved(make_head), opener=opener) == expected
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert opener.requests
    for request in opener.requests:
        assert request.unredirected_hdrs["Authorization"] == f"Bearer {TOKEN}"
        assert all(TOKEN not in value for value in request.headers.values())


def _workflow_steps() -> tuple[str, dict[str, str]]:
    text = (REPO_ROOT / ".github/workflows/test-hygiene.yml").read_text(encoding="utf-8")
    steps: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("      - name: "):
            current = line.strip()[len("- name: ") :]
            steps[current] = []
        if current is not None:
            steps[current].append(line)
    return text, {name: "\n".join(lines) for name, lines in steps.items()}


def test_hygiene_workflow_runs_label_actor_check_gated_on_pull_requests() -> None:
    text, steps = _workflow_steps()
    names = list(steps)
    assert names.index("Check module budget label actor") == names.index("Check module line budgets") + 1
    block = steps["Check module budget label actor"]
    assert "if: steps.bookkeeping_gate.outputs.skip != 'true'" in block
    assert 'if [ "$GITHUB_EVENT_NAME" = "pull_request" ]; then' in block
    assert "python3 scripts/check_module_budget_label_actor.py" in block
    for env_line in (
        "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
        "PULL_REQUEST_NUMBER: ${{ github.event.pull_request.number }}",
        "BASE_SHA: ${{ github.event.pull_request.base.sha }}",
        "HEAD_SHA: ${{ github.event.pull_request.head.sha }}",
    ):
        assert env_line in block
    for forbidden in ("GITHUB_ENV", "GITHUB_OUTPUT", "set -x", "git push", "git commit"):
        assert forbidden not in block
    permissions = text.split("permissions:", 1)[1].split("jobs:", 1)[0]
    assert "issues: read" in permissions
    assert ": write" not in text


def test_budget_step_only_relaxes_freeze_with_label_on_pull_requests() -> None:
    _, steps = _workflow_steps()
    block = steps["Check module line budgets"]
    assert (
        "HOLON_ALLOW_MODULE_BUDGET_CHANGE: "
        "${{ contains(github.event.pull_request.labels.*.name, 'module-budget-change') && '1' || '' }}"
    ) in block
    assert "--verify-base" in block
