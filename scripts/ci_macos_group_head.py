from __future__ import annotations

import http.client
import json
import os
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

DEFAULT_GRAPHQL_URL = "https://api.github.com/graphql"
TIMEOUT_SECONDS = 15
QUEUED = "QUEUED"
BRANCH_PREFIX = "refs/heads/"
QUERY = (
    "query($owner: String!, $name: String!, $branch: String!) { "
    "repository(owner: $owner, name: $name) { "
    "mergeQueue(branch: $branch) { "
    "entries(first: 100) { totalCount nodes { position state headCommit { oid } } } } } }"
)


class LookupFailure(ValueError):
    pass


class Entry(NamedTuple):
    position: int
    state: str
    oid: str


Fetch = Callable[[str, str, str, str, str], object]


def decide(head_sha: str, entries: Sequence[Entry]) -> tuple[bool, str]:
    own = [entry for entry in entries if entry.oid == head_sha]
    if len(own) != 1:
        return False, f"{len(own)} merge queue entries carry head {head_sha}"
    position = own[0].position
    building = [entry.position for entry in entries if entry.position > position and entry.state != QUEUED]
    if building:
        return True, f"entry at position {position} is not the head: position {max(building)} is building"
    return False, f"head of the build window at position {position}"


def _field(data: object, key: str) -> object:
    if not isinstance(data, dict):
        raise LookupFailure(f"expected an object holding {key}, got {data!r}")
    value = data.get(key)
    if value is None:
        raise LookupFailure(f"{key} is missing or null")
    return value


def _entry(node: object) -> Entry:
    position = _field(node, "position")
    state = _field(node, "state")
    oid = _field(_field(node, "headCommit"), "oid")
    if isinstance(position, bool) or not isinstance(position, int):
        raise LookupFailure(f"merge queue entry position is not an integer: {node!r}")
    if not isinstance(state, str) or not isinstance(oid, str):
        raise LookupFailure(f"malformed merge queue entry {node!r}")
    return Entry(position, state, oid)


def _graphql_error(data: object) -> str | None:
    if not isinstance(data, dict) or "errors" not in data:
        return None
    errors = data["errors"]
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return str(errors[0].get("message"))
    return repr(errors)


def parse_entries(data: object) -> list[Entry]:
    error = _graphql_error(data)
    if error is not None:
        raise LookupFailure(f"GraphQL error: {error}")
    listing = _field(_field(_field(_field(data, "data"), "repository"), "mergeQueue"), "entries")
    nodes = _field(listing, "nodes")
    total = _field(listing, "totalCount")
    if not isinstance(nodes, list):
        raise LookupFailure(f"merge queue nodes is not a list: {nodes!r}")
    if isinstance(total, bool) or not isinstance(total, int) or total != len(nodes):
        raise LookupFailure(f"merge queue totalCount {total!r} does not match {len(nodes)} listed entries")
    return [_entry(node) for node in nodes]


def fetch_merge_queue(url: str, token: str, owner: str, name: str, branch: str) -> object:
    variables = {"owner": owner, "name": name, "branch": branch}
    body = json.dumps({"query": QUERY, "variables": variables}).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "holon-coherence-ci",
    }
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        payload: object = json.load(response)
    return payload


def _event_target(env: Mapping[str, str]) -> tuple[str, str]:
    event_path = env.get("GITHUB_EVENT_PATH", "")
    if not event_path:
        raise LookupFailure("GITHUB_EVENT_PATH missing")
    group = _field(json.loads(Path(event_path).read_text(encoding="utf-8")), "merge_group")
    head_sha = _field(group, "head_sha")
    base_ref = _field(group, "base_ref")
    if not isinstance(head_sha, str) or not head_sha:
        raise LookupFailure(f"merge_group.head_sha is not a commit: {head_sha!r}")
    if not isinstance(base_ref, str) or not base_ref.startswith(BRANCH_PREFIX) or base_ref == BRANCH_PREFIX:
        raise LookupFailure(f"merge_group.base_ref is not {BRANCH_PREFIX}<branch>: {base_ref!r}")
    return head_sha, base_ref.removeprefix(BRANCH_PREFIX)


def evaluate(env: Mapping[str, str], fetch: Fetch) -> tuple[bool, str]:
    event_name = env.get("GITHUB_EVENT_NAME", "")
    if event_name != "merge_group":
        return False, f"{event_name or 'unknown'} run: macOS runs without a merge queue lookup"
    token = env.get("GITHUB_TOKEN", "")
    if not token:
        return False, "GITHUB_TOKEN missing: macOS runs"
    repository = env.get("GITHUB_REPOSITORY", "")
    owner, _, name = repository.partition("/")
    if not owner or not name or "/" in name:
        return False, f"GITHUB_REPOSITORY {repository!r} is not owner/name: macOS runs"
    try:
        head_sha, branch = _event_target(env)
        url = env.get("GITHUB_GRAPHQL_URL") or DEFAULT_GRAPHQL_URL
        entries = parse_entries(fetch(url, token, owner, name, branch))
    except (OSError, ValueError, http.client.HTTPException) as error:
        return False, f"merge queue lookup failed: {error}"
    return decide(head_sha, entries)


def main() -> None:
    skip, reason = evaluate(os.environ, fetch_merge_queue)
    line = " ".join(reason.split())
    print(f"::notice title=macOS group head::{line}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(f"skip={'true' if skip else 'false'}\nreason={line}\n")


if __name__ == "__main__":
    main()
