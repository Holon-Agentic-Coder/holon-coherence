#!/usr/bin/env python3
from __future__ import annotations

import argparse
import http.client
import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from scripts.ci_timing_record import (
        RECORD_FILE,
        TimingRecord,
        annotation,
        artefact_name,
        build_record,
        notice,
        parse_junit,
        read_junit,
        write_record,
    )
    from scripts.ci_timing_verdict import (
        ACCEPT_LABEL,
        Offender,
        Skip,
        Verdict,
        check_ceiling,
        check_relative,
        count_new_tests,
        decide,
        format_offenders,
        rolling_median,
        slow_test_offenders,
    )
except ModuleNotFoundError:
    _scripts_dir = str(Path(__file__).resolve().parent)
    if _scripts_dir not in sys.path:
        # why: python3 -I omits the script directory from sys.path
        sys.path.insert(0, _scripts_dir)
    from ci_timing_record import (  # type: ignore[no-redef]
        RECORD_FILE,
        TimingRecord,
        annotation,
        artefact_name,
        build_record,
        notice,
        parse_junit,
        read_junit,
        write_record,
    )
    from ci_timing_verdict import (  # type: ignore[no-redef]
        ACCEPT_LABEL,
        Offender,
        Skip,
        Verdict,
        check_ceiling,
        check_relative,
        count_new_tests,
        decide,
        format_offenders,
        rolling_median,
        slow_test_offenders,
    )

__all__ = [
    "ACCEPT_LABEL",
    "Offender",
    "Skip",
    "TimingRecord",
    "artefact_name",
    "check_ceiling",
    "check_relative",
    "count_new_tests",
    "decide",
    "format_offenders",
    "parse_junit",
    "read_junit",
    "rolling_median",
    "slow_test_offenders",
]

HTTP_TIMEOUT_S = 20
REDIRECT_CODES = (301, 302, 303, 307, 308)
MAX_DOWNLOAD_ATTEMPTS_MULTIPLIER = 2
FETCH_ERRORS = (OSError, http.client.HTTPException, KeyError, TypeError, ValueError, AttributeError, zipfile.BadZipFile)


def is_main_artifact(artifact: Mapping[str, Any]) -> bool:
    run = artifact.get("workflow_run") or {}
    same_repo = run.get("repository_id") is not None and run.get("head_repository_id") == run.get("repository_id")
    return not artifact.get("expired") and run.get("head_branch") == "main" and same_repo


def select_main_artifacts(artifacts: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    selected = [artifact for artifact in artifacts if is_main_artifact(artifact)]
    return sorted(selected, key=lambda artifact: artifact.get("created_at", ""), reverse=True)


@dataclass
class Fetchers:
    list_artifacts: Callable[[str], list[Mapping[str, Any]]]
    download_record: Callable[[Mapping[str, Any]], TimingRecord | None]
    pr_labels: Callable[[int], list[str]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _request(url: str, token: str) -> urllib.request.Request:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def _get_json(url: str, token: str) -> Any:
    with urllib.request.urlopen(_request(url, token), timeout=HTTP_TIMEOUT_S) as response:
        return json.load(response)


def _download_zip(url: str, token: str) -> bytes:
    try:
        with urllib.request.build_opener(_NoRedirect()).open(_request(url, token), timeout=HTTP_TIMEOUT_S) as response:
            body: bytes = response.read()
            return body
    except urllib.error.HTTPError as exc:
        location = exc.headers.get("Location")
        if exc.code not in REDIRECT_CODES or not location:
            raise
    with urllib.request.urlopen(location, timeout=HTTP_TIMEOUT_S) as response:
        redirected: bytes = response.read()
        return redirected


def _event_labels(event_path: str) -> list[str]:
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
        return [label["name"] for label in (event.get("pull_request") or {}).get("labels", [])]
    except FETCH_ERRORS:
        return []


def github_fetchers(api_url: str, repo: str, token: str, event_path: str = "") -> Fetchers:
    base = f"{api_url.rstrip('/')}/repos/{repo}"

    def list_artifacts(name: str) -> list[Mapping[str, Any]]:
        artifacts: list[Mapping[str, Any]] = _get_json(
            f"{base}/actions/artifacts?name={urllib.parse.quote(name)}&per_page=100", token
        )["artifacts"]
        return artifacts

    def download_record(artifact: Mapping[str, Any]) -> TimingRecord | None:
        try:
            with zipfile.ZipFile(io.BytesIO(_download_zip(artifact["archive_download_url"], token))) as archive:
                return TimingRecord.from_json(archive.read(RECORD_FILE).decode("utf-8"))
        except FETCH_ERRORS as exc:
            notice(f"artefact {artifact.get('id')} could not be read ({exc}); skipped")
            return None

    def pr_labels(number: int) -> list[str]:
        try:
            return [label["name"] for label in _get_json(f"{base}/issues/{number}/labels", token)]
        except FETCH_ERRORS as exc:
            notice(f"live label lookup for #{number} failed ({exc}); using the event payload labels")
            return _event_labels(event_path)

    return Fetchers(list_artifacts, download_record, pr_labels)


def _percent(text: str) -> float:
    return float(text) / 100


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a positive whole number, got {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {value}")
    return value


def _pr_number(text: str) -> int | None:
    if not text.strip():
        return None
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a pull-request number, got {text!r}") from None


def _epoch(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CI timing regression gate (standard library only).")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("record", "write timing.json and enforce the ceiling"),
        ("compare", "gate a pull request"),
    ):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--workflow", required=True)
        sub.add_argument("--job", required=True)
        sub.add_argument("--os", required=True, dest="os_name", metavar="OS")
        sub.add_argument("--started-at", required=True, type=_epoch, help="job start, epoch seconds")
        sub.add_argument("--junit", type=Path, help="pytest JUnit XML report for per-test times")
        sub.add_argument("--out", required=True, type=Path, help="directory for timing.json")
        sub.add_argument("--ceiling", type=float, default=300, help="absolute limit in seconds (default 300)")
    compare = commands.choices["compare"]
    compare.add_argument("--artifact-name", help="default: ci-timing-<job>-<os>")
    compare.add_argument("--baseline-count", type=_positive_int, default=5)
    compare.add_argument("--tolerance-percent", type=_percent, default=0.5, dest="tolerance")
    compare.add_argument("--min-delta", type=float, default=30)
    compare.add_argument("--accept-label", default=ACCEPT_LABEL)
    compare.add_argument("--pr-number", type=_pr_number, help="empty means no pull request")
    compare.add_argument("--test-tolerance-percent", type=_percent, default=0.5, dest="test_tolerance")
    compare.add_argument("--test-min-delta", type=float, default=5)
    compare.add_argument("--test-limit", type=_positive_int, default=10)
    return parser


def _summarise(lines: list[str], env: Mapping[str, str]) -> None:
    print("\n".join(lines))
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("```text\n" + "\n".join(lines) + "\n```\n")


def run_record(args: argparse.Namespace, now: float, env: Mapping[str, str]) -> int:
    record = build_record(args, now, env)
    path = write_record(record, args.out)
    print(f"{record.job} ({record.os}): {record.duration_s:.0f} s, {len(record.tests)} test times -> {path}")
    failure = check_ceiling(record.duration_s, args.ceiling)
    if failure:
        print(annotation("error", f"CI timing {record.job} ({record.os}): {failure}"))
    return 1 if failure else 0


def load_baseline(fetchers: Fetchers, name: str, count: int) -> list[TimingRecord]:
    try:
        artifacts = select_main_artifacts(fetchers.list_artifacts(name))
    except FETCH_ERRORS as exc:
        notice(f"artefact listing for {name} failed ({exc}); treating as 0 main records")
        return []
    max_download_attempts = MAX_DOWNLOAD_ATTEMPTS_MULTIPLIER * count
    records: list[TimingRecord] = []
    for artifact in artifacts[:max_download_attempts]:
        record = fetchers.download_record(artifact)
        records += [record] if record else []
        if len(records) >= count:
            return records
    if len(artifacts) > max_download_attempts:
        notice(f"stopped after {max_download_attempts} artefact downloads for {name}; {len(records)} readable")
    return records


def _accepted(fetchers: Fetchers, pr_number: int | None, label: str) -> bool:
    return pr_number is not None and label in fetchers.pr_labels(pr_number)


def run_compare(args: argparse.Namespace, fetchers: Fetchers, now: float, env: Mapping[str, str]) -> int:
    current = build_record(args, now, env)
    write_record(current, args.out)
    baseline = load_baseline(fetchers, args.artifact_name or artefact_name(args.job, args.os_name), args.baseline_count)
    verdict = decide(
        current.duration_s,
        [record.duration_s for record in baseline],
        count=args.baseline_count,
        tolerance=args.tolerance,
        min_delta=args.min_delta,
        ceiling=args.ceiling,
        accepted=_accepted(fetchers, args.pr_number, args.accept_label),
        accept_label=args.accept_label,
    )
    report = _test_report(args, current, baseline)
    _summarise([f"CI timing {current.job} ({current.os}): {verdict.status}, {current.duration_s:.0f} s", *report], env)
    _annotate(verdict, f"CI timing {current.job} ({current.os})", report)
    return 1 if verdict.status == "fail" else 0


def _test_report(args: argparse.Namespace, current: TimingRecord, baseline: list[TimingRecord]) -> list[str]:
    if args.junit is None:
        return []
    if not baseline:
        return ["no main baseline yet; per-test comparison skipped"]
    offenders = slow_test_offenders(
        current.tests, baseline, tolerance=args.test_tolerance, min_delta=args.test_min_delta, limit=args.test_limit
    )
    lines = format_offenders(offenders, args.test_tolerance, args.test_min_delta)
    new = count_new_tests(current.tests, baseline)
    return lines + ([f"{new} new tests without a baseline"] if new else [])


def _annotate(verdict: Verdict, prefix: str, report: list[str]) -> None:
    for message in verdict.notices:
        notice(f"{prefix}: {message}")
    level = {"pass": "notice", "warn": "warning", "fail": "error"}[verdict.status]
    detail = "\n".join(["", "Slowest-growing tests:", *report]) if verdict.status == "fail" and report else ""
    if verdict.messages:
        print(annotation(level, f"{prefix}: " + "; ".join(verdict.messages) + detail))


def main(
    argv: list[str] | None = None,
    *,
    fetchers: Fetchers | None = None,
    now: Callable[[], float] = time.time,
    env: Mapping[str, str] = os.environ,
) -> int:
    args = build_parser().parse_args(argv)
    if args.started_at is None:
        notice("CI timing: no start timestamp; gate skipped")
        return 0
    if args.command == "record":
        return run_record(args, now(), env)
    if fetchers is None:
        fetchers = github_fetchers(
            env.get("GITHUB_API_URL", "https://api.github.com"),
            env.get("GITHUB_REPOSITORY", ""),
            env.get("GITHUB_TOKEN", ""),
            env.get("GITHUB_EVENT_PATH", ""),
        )
    return run_compare(args, fetchers, now(), env)


if __name__ == "__main__":
    sys.exit(main())
