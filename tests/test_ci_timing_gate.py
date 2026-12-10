from __future__ import annotations

import http.client
import io
import json
import pathlib
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any, NoReturn

import pytest

from scripts import ci_timing_gate
from scripts.ci_timing_gate import (
    ACCEPT_LABEL,
    Fetchers,
    Offender,
    Skip,
    TimingRecord,
    _request,
    artefact_name,
    check_ceiling,
    check_relative,
    count_new_tests,
    decide,
    format_offenders,
    github_fetchers,
    main,
    parse_junit,
    read_junit,
    rolling_median,
    select_main_artifacts,
    test_offenders,
)

RULES: dict[str, Any] = {"count": 5, "tolerance": 0.5, "min_delta": 30.0, "ceiling": 300.0, "accepted": False}


@pytest.fixture(autouse=True)
def _no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


def make_record(duration: float, tests: dict[str, float] | None = None) -> TimingRecord:
    return TimingRecord("Test - Unit", "unit", "Linux", duration, 0.0, duration, tests=tests or {})


def main_artifact(index: int, **run_overrides: object) -> dict[str, Any]:
    run = {"id": index, "head_branch": "main", "repository_id": 1, "head_repository_id": 1, **run_overrides}
    return {"id": index, "expired": False, "created_at": f"2026-10-{28 - index:02d}T00:00:00Z", "workflow_run": run}


def fake_fetchers(records: Sequence[TimingRecord | None], labels: tuple[str, ...] = ()) -> Fetchers:
    artifacts = [main_artifact(index) for index in range(len(records))]
    return Fetchers(
        list_artifacts=lambda name: list(reversed(artifacts)),
        download_record=lambda artifact: records[artifact["id"]],
        pr_labels=lambda number: list(labels),
    )


def run_compare(
    tmp_path: pathlib.Path, duration: float, fetchers: Fetchers, *extra: str, env: dict[str, str] | None = None
) -> int:
    argv = [
        "compare",
        *("--workflow", "Test - Unit", "--job", "unit", "--os", "Linux", "--started-at", "1000"),
        *("--out", str(tmp_path / "out"), "--baseline-count", "5", "--tolerance-percent", "50"),
        *("--min-delta", "30", "--ceiling", "300", "--pr-number", "7"),
        *extra,
    ]
    return main(argv, fetchers=fetchers, now=lambda: 1000 + duration, env=env or {})


def write_junit(path: pathlib.Path, times: dict[str, float]) -> pathlib.Path:
    cases = "".join(
        f'<testcase classname="{test.split("::")[0]}" name="{test.split("::")[1]}" time="{seconds}" />'
        for test, seconds in times.items()
    )
    path.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{cases}</testsuite></testsuites>')
    return path


def test_rolling_median_odd_and_even() -> None:
    assert rolling_median([3, 1, 2]) == 2
    assert rolling_median([4, 1, 3, 2]) == 2.5


def test_only_most_recent_count_records_form_the_baseline() -> None:
    recent_five_durations = [60, 60, 60, 60, 60]
    stale_outlier_duration = 1000
    # why: only the newest count runs enter the median so stale outliers beyond the window cannot skew regressions
    assert check_relative(85, [*recent_five_durations, stale_outlier_duration], 5, 0.5, 30) is None
    assert check_relative(100, [*recent_five_durations, 10], 5, 0.5, 30) is not None


def test_compare_downloads_only_count_records(tmp_path: pathlib.Path) -> None:
    downloaded: list[int] = []
    records = [make_record(60)] * 8
    fetchers = fake_fetchers(records)
    inner = fetchers.download_record

    def recording(artifact: Mapping[str, Any]) -> TimingRecord | None:
        downloaded.append(artifact["id"])
        return inner(artifact)

    fetchers.download_record = recording
    assert run_compare(tmp_path, 60, fetchers) == 0
    assert downloaded == [0, 1, 2, 3, 4]


def test_pass_inside_tolerance() -> None:
    assert decide(140, [100] * 5, **RULES).status == "pass"
    assert decide(135, [100] * 5, **RULES).status == "pass"


@pytest.mark.parametrize(
    ("median", "current", "status"),
    [
        pytest.param(30, 50, "pass", id="delta-below-floor"),
        pytest.param(200, 240, "pass", id="below-tolerance"),
        pytest.param(60, 100, "fail", id="both-exceeded"),
        pytest.param(60, 90, "pass", id="exact-tolerance-and-floor-boundary"),
        pytest.param(100, 150, "pass", id="exact-tolerance-boundary"),
        pytest.param(20, 50, "pass", id="exact-floor-boundary"),
    ],
)
def test_both_thresholds_must_be_exceeded(median: int, current: int, status: str) -> None:
    assert decide(current, [median] * 5, **RULES).status == status


def test_relative_failure_message_states_numbers_and_thresholds() -> None:
    message = check_relative(100, [60] * 5, 5, 0.5, 30)
    assert isinstance(message, str)
    for fragment in ("100 s", "+67%", "+40 s", "median 60 s", "50%", "30 s"):
        assert fragment in message


def test_ceiling_boundary() -> None:
    assert check_ceiling(300, 300) is None
    message = check_ceiling(301, 300)
    assert message is not None
    assert "300 s" in message


def test_ceiling_fails_with_matching_baseline_and_without_baseline() -> None:
    assert decide(301, [301] * 5, **RULES).status == "fail"
    assert decide(301, [], **RULES).status == "fail"
    assert decide(300, [], **RULES).status == "pass"


@pytest.mark.parametrize("available", [0, 4])
def test_cold_start_skips_relative_check(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], available: int
) -> None:
    fetchers = fake_fetchers([make_record(10)] * available)
    assert run_compare(tmp_path, 200, fetchers) == 0
    assert f"relative check skipped: only {available} of 5 main records; ceiling only" in capsys.readouterr().out
    assert run_compare(tmp_path, 301, fetchers) == 1


def test_check_relative_returns_skip_when_baseline_short() -> None:
    assert isinstance(check_relative(500, [10] * 4, 5, 0.5, 30), Skip)


def test_listing_failure_degrades_to_cold_start(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    def broken(name: str) -> NoReturn:
        raise OSError("HTTP 502")

    fetchers = Fetchers(broken, lambda artifact: None, lambda number: [])
    assert run_compare(tmp_path, 200, fetchers) == 0
    out = capsys.readouterr().out
    assert "treating as 0 main records" in out
    assert "relative check skipped: only 0 of 5" in out


def test_truncated_http_response_degrades_to_cold_start(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def truncated(name: str) -> NoReturn:
        raise http.client.IncompleteRead(b"")

    fetchers = Fetchers(truncated, lambda artifact: None, lambda number: [])
    assert run_compare(tmp_path, 200, fetchers) == 0
    assert "treating as 0 main records" in capsys.readouterr().out


def test_pr_labels_fall_back_to_event_on_truncated_response(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def truncated(url: str, token: str) -> NoReturn:
        raise http.client.IncompleteRead(b"")

    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"labels": [{"name": ACCEPT_LABEL}]}}))
    monkeypatch.setattr(ci_timing_gate, "_get_json", truncated)
    assert github_fetchers("https://example.invalid", "o/r", "", str(event)).pr_labels(7) == [ACCEPT_LABEL]
    assert "using the event payload labels" in capsys.readouterr().out


@pytest.mark.parametrize("payload", [[], {"pull_request": {"labels": [{"id": 1}]}}, {"pull_request": {"labels": 3}}])
def test_malformed_event_payload_yields_no_labels(tmp_path: pathlib.Path, payload: object) -> None:
    event = tmp_path / "event.json"
    event.write_text(json.dumps(payload))
    assert ci_timing_gate._event_labels(str(event)) == []


def test_download_record_skips_truncated_archive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def truncated(url: str, token: str) -> NoReturn:
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(ci_timing_gate, "_download_zip", truncated)
    fetchers = github_fetchers("https://example.invalid", "o/r", "")
    assert fetchers.download_record({"id": 3, "archive_download_url": "https://example.invalid/zip"}) is None
    assert "artefact 3 could not be read" in capsys.readouterr().out


def test_pr_labels_fall_back_to_event_on_forbidden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(url: str, token: str) -> NoReturn:
        raise urllib.error.HTTPError(url, 403, "Forbidden", http.client.HTTPMessage(), None)

    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"labels": [{"name": ACCEPT_LABEL}]}}))
    monkeypatch.setattr(ci_timing_gate, "_get_json", forbidden)
    assert github_fetchers("https://example.invalid", "o/r", "t", str(event)).pr_labels(7) == [ACCEPT_LABEL]
    assert "live label lookup for #7 failed (HTTP Error 403: Forbidden)" in capsys.readouterr().out


def _redirecting_opener(
    monkeypatch: pytest.MonkeyPatch, code: int, headers: dict[str, str]
) -> list[urllib.request.BaseHandler]:
    handlers: list[urllib.request.BaseHandler] = []
    message = http.client.HTTPMessage()
    for name, value in headers.items():
        message[name] = value

    class Opener:
        def open(self, request: urllib.request.Request, timeout: float) -> NoReturn:
            raise urllib.error.HTTPError(request.full_url, code, "redirect", message, None)

    def build_opener(*given: urllib.request.BaseHandler) -> Opener:
        handlers.extend(given)
        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    return handlers


def test_download_zip_follows_redirect_without_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    handlers = _redirecting_opener(monkeypatch, 302, {"Location": "https://blob.invalid/x"})
    followed: list[str] = []

    def urlopen(target: str, timeout: float) -> io.BytesIO:
        followed.append(target)
        return io.BytesIO(b"archive")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert ci_timing_gate._download_zip("https://example.invalid/zip", "t") == b"archive"
    assert [type(handler) for handler in handlers] == [ci_timing_gate._NoRedirect]
    assert followed == ["https://blob.invalid/x"]


@pytest.mark.parametrize(("code", "headers"), [(404, {}), (302, {})])
def test_download_zip_reraises_non_redirect_errors(
    monkeypatch: pytest.MonkeyPatch, code: int, headers: dict[str, str]
) -> None:
    _redirecting_opener(monkeypatch, code, headers)

    def urlopen(target: str, timeout: float) -> NoReturn:
        raise AssertionError("no follow-up request expected")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(urllib.error.HTTPError) as raised:
        ci_timing_gate._download_zip("https://example.invalid/zip", "t")
    assert raised.value.code == code


def test_download_attempts_are_capped(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    attempts: list[int] = []
    fetchers = fake_fetchers([make_record(60)] * 20)
    fetchers.download_record = lambda artifact: attempts.append(artifact["id"])
    assert run_compare(tmp_path, 200, fetchers) == 0
    assert len(attempts) == 10
    assert "stopped after 10 artefact downloads" in capsys.readouterr().out


@pytest.mark.parametrize("started_at", ["", "nan", "inf"])
@pytest.mark.parametrize("command", ["record", "compare"])
def test_missing_start_timestamp_skips_the_gate(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], command: str, started_at: str
) -> None:
    argv = [command, "--workflow", "w", "--job", "unit", "--os", "Linux", "--started-at", started_at]
    argv += ["--out", str(tmp_path)]
    assert main(argv, fetchers=fake_fetchers([]), now=lambda: 1000, env={}) == 0
    assert "no start timestamp; gate skipped" in capsys.readouterr().out
    assert not (tmp_path / "timing.json").exists()


def test_unreadable_artefacts_shrink_the_baseline(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    fetchers = fake_fetchers([make_record(60)] * 5)
    fetchers.download_record = lambda artifact: None if artifact["id"] == 0 else make_record(60)
    assert run_compare(tmp_path, 200, fetchers) == 0
    assert "only 4 of 5" in capsys.readouterr().out


def test_label_turns_relative_failure_into_warning(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    records = [make_record(60)] * 5
    assert run_compare(tmp_path, 100, fake_fetchers(records)) == 1
    assert "::error::" in capsys.readouterr().out
    assert run_compare(tmp_path, 100, fake_fetchers(records, labels=(ACCEPT_LABEL,))) == 0
    out = capsys.readouterr().out
    assert "::warning::" in out
    assert f"accepted by the pull-request label '{ACCEPT_LABEL}'" in out


def test_label_never_overrides_the_ceiling(tmp_path: pathlib.Path) -> None:
    assert decide(301, [100] * 5, **{**RULES, "accepted": True}).status == "fail"
    assert run_compare(tmp_path, 301, fake_fetchers([make_record(100)] * 5, labels=(ACCEPT_LABEL,))) == 1


def test_labels_not_read_without_pr_number(tmp_path: pathlib.Path) -> None:
    def unexpected(number: int | None) -> NoReturn:
        raise AssertionError("labels must not be read")

    fetchers = fake_fetchers([make_record(60)] * 5)
    fetchers.pr_labels = unexpected
    argv = ["compare", "--workflow", "w", "--job", "unit", "--os", "Linux", "--started-at", "0"]
    assert main([*argv, "--out", str(tmp_path)], fetchers=fetchers, now=lambda: 60, env={}) == 0


@pytest.mark.parametrize("pr_number", ["", "  "])
def test_blank_pr_number_means_no_label(tmp_path: pathlib.Path, pr_number: str) -> None:
    def unexpected(number: int | None) -> NoReturn:
        raise AssertionError("labels must not be read")

    fetchers = fake_fetchers([make_record(60)] * 5, labels=(ACCEPT_LABEL,))
    fetchers.pr_labels = unexpected
    assert run_compare(tmp_path, 100, fetchers, "--pr-number", pr_number) == 1


def test_non_numeric_pr_number_is_rejected(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        run_compare(tmp_path, 60, fake_fetchers([]), "--pr-number", "seven")
    assert raised.value.code == 2
    assert "expected a pull-request number, got 'seven'" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--baseline-count", "--test-limit"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_counts_below_one_are_rejected(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], flag: str, value: str
) -> None:
    with pytest.raises(SystemExit) as raised:
        run_compare(tmp_path, 60, fake_fetchers([]), flag, value)
    assert raised.value.code == 2
    assert f"must be at least 1, got {value}" in capsys.readouterr().err


def test_non_integer_count_is_rejected(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        run_compare(tmp_path, 60, fake_fetchers([]), "--test-limit", "2.5")
    assert "expected a positive whole number, got '2.5'" in capsys.readouterr().err


def test_offenders_ordered_by_delta_with_both_thresholds_and_limit() -> None:
    baseline = [make_record(60, {f"t::{i}": 10.0 for i in range(15)} | {"t::small": 2.0, "t::flat": 20.0})] * 3
    current = {f"t::{i}": 16.0 + i for i in range(15)} | {"t::small": 6.0, "t::flat": 26.0}
    offenders = test_offenders(current, baseline)
    assert [o.test for o in offenders] == [f"t::{i}" for i in range(14, 4, -1)]
    assert len(offenders) == 10
    assert {"t::small", "t::flat"}.isdisjoint(o.test for o in offenders)
    assert len(test_offenders(current, baseline, limit=3)) == 3


def test_offender_boundaries_and_new_tests() -> None:
    baseline = [make_record(60, {"a::x": 10.0})]
    assert test_offenders({"a::x": 15.0}, baseline) == []
    assert test_offenders({"a::x": 15.1}, baseline) == [Offender("a::x", 10.0, 15.1)]
    assert count_new_tests({"a::x": 1.0, "a::new": 1.0}, baseline) == 1


def test_format_offenders() -> None:
    assert format_offenders([]) == ["no test grew by more than 50% and 5 s"]
    lines = format_offenders([Offender("tests.t::slow", 10.0, 25.0)])
    assert "tests.t::slow" in lines[1]
    assert "+15.0s" in lines[1]
    assert "+150%" in lines[1]


def test_report_printed_on_passing_run_without_changing_exit(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit = write_junit(tmp_path / "junit.xml", {"t.m::slow": 40.0})
    records = [make_record(60, {"t.m::slow": 10.0})] * 5
    assert run_compare(tmp_path, 60, fake_fetchers(records), "--junit", str(junit)) == 0
    out = capsys.readouterr().out
    assert "t.m::slow" in out
    assert "::error::" not in out


def test_report_without_baseline_skips_per_test_comparison(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit = write_junit(tmp_path / "junit.xml", {"t.m::slow": 40.0})
    assert run_compare(tmp_path, 60, fake_fetchers([]), "--junit", str(junit)) == 0
    out = capsys.readouterr().out
    assert "no main baseline yet; per-test comparison skipped" in out
    assert "no test grew" not in out
    assert "new tests without a baseline" not in out


def test_report_appended_to_failure_message(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    junit = write_junit(tmp_path / "junit.xml", {"t.m::slow": 40.0, "t.m::new": 1.0})
    records = [make_record(60, {"t.m::slow": 10.0})] * 5
    assert run_compare(tmp_path, 120, fake_fetchers(records), "--junit", str(junit)) == 1
    error = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("::error::"))
    assert "Slowest-growing tests:" in error
    assert "t.m::slow" in error
    assert "1 new tests without a baseline" in error


def test_step_summary_is_appended(tmp_path: pathlib.Path) -> None:
    summary = tmp_path / "summary.md"
    summary.write_text("existing\n")
    run_compare(tmp_path, 60, fake_fetchers([make_record(60)] * 5), env={"GITHUB_STEP_SUMMARY": str(summary)})
    text = summary.read_text()
    assert text.startswith("existing\n")
    assert "CI timing unit (Linux): pass, 60 s" in text


def test_parse_junit_testsuites_root() -> None:
    text = (
        '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest">'
        '<testcase classname="tests.test_a.TestX" name="test_one" time="1.5" />'
        '<testcase classname="tests.test_a" name="test_param[a-1]" time="0.25"><skipped /></testcase>'
        '<testcase classname="tests.test_a" name="test_no_time" />'
        "</testsuite></testsuites>"
    )
    assert parse_junit(text) == {
        "tests.test_a.TestX::test_one": 1.5,
        "tests.test_a::test_param[a-1]": 0.25,
        "tests.test_a::test_no_time": 0.0,
    }


def test_parse_junit_bare_testsuite_and_duplicates() -> None:
    case = '<testcase classname="c" name="n" time="{}" />'
    text = f"<testsuite>{case.format(1)}{case.format(2)}</testsuite>"
    assert parse_junit(text) == {"c::n": 3.0}


def test_read_junit_missing_and_malformed(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert read_junit(None) == {}
    assert read_junit(tmp_path / "absent.xml") == {}
    bad = tmp_path / "bad.xml"
    bad.write_text("<testsuite")
    assert read_junit(bad) == {}
    assert "per-test times omitted" in capsys.readouterr().out


def test_record_writes_timing_json(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    junit = write_junit(tmp_path / "junit.xml", {"t.m::a": 1.25})
    argv = ["record", "--workflow", "Test - Unit", "--job", "unit", "--os", "macOS", "--started-at", "1000"]
    argv += ["--junit", str(junit), "--out", str(tmp_path / "out"), "--ceiling", "300"]
    env = {"GITHUB_SHA": "abc123", "GITHUB_RUN_ID": "42"}
    assert main(argv, now=lambda: 1115.04, env=env) == 0
    data = json.loads((tmp_path / "out" / "timing.json").read_text())
    assert data["job"] == "unit"
    assert data["os"] == "macOS"
    assert data["duration_s"] == 115.0
    assert data["tests"] == {"t.m::a": 1.25}
    assert data["sha"] == "abc123"
    assert data["run_id"] == "42"
    assert "unit (macOS): 115 s" in capsys.readouterr().out


def test_record_enforces_ceiling(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["record", "--workflow", "w", "--job", "unit", "--os", "Linux", "--started-at", "0", "--out", str(tmp_path)]
    assert main(argv, now=lambda: 301, env={}) == 1
    assert "::error::" in capsys.readouterr().out
    assert main(argv, now=lambda: 300, env={}) == 0


def test_record_round_trip_and_unknown_schema(capsys: pytest.CaptureFixture[str]) -> None:
    record = make_record(53, {"a::b": 1.0})
    assert TimingRecord.from_json(record.to_json()) == record
    assert TimingRecord.from_json(json.dumps({"schema": 2, "job": "unit"})) is None
    assert "unknown schema 2" in capsys.readouterr().out
    assert TimingRecord.from_json("[]") is None
    assert "not a JSON object" in capsys.readouterr().out


@pytest.mark.parametrize(
    "overrides",
    [
        {"duration_s": None},
        {"duration_s": "53"},
        {"duration_s": True},
        {"duration_s": 0},
        {"duration_s": float("nan")},
        {"tests": ["a::b"]},
        {"tests": {"a::b": "1.0"}},
        {"tests": {"a::b": None}},
    ],
)
def test_record_with_malformed_values_is_ignored(
    overrides: dict[str, object], capsys: pytest.CaptureFixture[str]
) -> None:
    data = {**json.loads(make_record(53, {"a::b": 1.0}).to_json()), **overrides}
    assert TimingRecord.from_json(json.dumps(data)) is None
    assert "non-numeric duration or test time" in capsys.readouterr().out


def test_malformed_record_shrinks_the_baseline(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = TimingRecord.from_json(json.dumps({**json.loads(make_record(60).to_json()), "duration_s": None}))
    assert bad is None
    assert run_compare(tmp_path, 200, fake_fetchers([bad] + [make_record(60)] * 4)) == 0
    assert "only 4 of 5 main records" in capsys.readouterr().out


def test_artefact_name() -> None:
    assert artefact_name("unit", "macOS") == "ci-timing-unit-macOS"


def test_select_main_artifacts_filters_and_orders() -> None:
    newest, older = main_artifact(0), main_artifact(3)
    expired = {**main_artifact(1), "expired": True}
    branch = main_artifact(2, head_branch="feature")
    fork = main_artifact(4, head_repository_id=99)
    no_run = {"id": 5, "expired": False, "created_at": "2026-10-01T00:00:00Z"}
    assert select_main_artifacts([older, expired, fork, newest, branch, no_run]) == [newest, older]


def test_request_omits_authorisation_without_token() -> None:
    assert _request("https://example.invalid", "").get_header("Authorization") is None
    assert _request("https://example.invalid", "t").get_header("Authorization") == "Bearer t"


CONSECUTIVE_MAIN_RUNS = [
    ("unit ubuntu", 62, 53),
    ("unit macOS", 102, 115),
    ("integration", 81, 79),
    ("hygiene", 54, 49),
    ("docker-build", 33, 39),
]

WORST_HEALTHY_DEVIATIONS = [
    ("unit ubuntu +38 %/+24 s", 63, 87),
    ("integration +31 %/+22 s", 71, 93),
    ("unit macOS +28 %/+26 s", 93, 119),
]


@pytest.mark.parametrize(("job", "previous", "latest"), CONSECUTIVE_MAIN_RUNS)
def test_replay_consecutive_main_runs_pass(job: str, previous: int, latest: int) -> None:
    assert decide(latest, [previous], **{**RULES, "count": 1}).status == "pass", job


@pytest.mark.parametrize(("job", "median", "current"), WORST_HEALTHY_DEVIATIONS)
def test_replay_worst_healthy_deviations_pass(job: str, median: int, current: int) -> None:
    assert decide(current, [median] * 5, **RULES).status == "pass", job


def test_replay_window_maximum_passes_ceiling() -> None:
    largest_measured_macos_job_seconds = 130
    assert check_ceiling(largest_measured_macos_job_seconds, 300) is None


def test_replay_negative_control_doubling_fails() -> None:
    doubled_ubuntu_job_seconds = 106
    assert decide(doubled_ubuntu_job_seconds, [53] * 5, **RULES).status == "fail"


def test_standalone_isolated_script_record_and_compare_help(tmp_path: pathlib.Path) -> None:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    junit = write_junit(tmp_path / "junit.xml", {"t.m::a": 1.25})
    out_dir = tmp_path / "out"
    started_at = f"{time.time() - 5:.1f}"
    record_result = subprocess.run(
        [
            "python3",
            "-I",
            "scripts/ci_timing_gate.py",
            "record",
            "--workflow",
            "Test - Unit",
            "--job",
            "unit",
            "--os",
            "Linux",
            "--started-at",
            started_at,
            "--junit",
            str(junit),
            "--out",
            str(out_dir),
            "--ceiling",
            "300",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert record_result.returncode == 0, record_result.stderr
    timing_path = out_dir / "timing.json"
    assert timing_path.is_file()
    data = json.loads(timing_path.read_text(encoding="utf-8"))
    assert data["schema"] == 1
    assert data["workflow"] == "Test - Unit"
    assert data["job"] == "unit"
    assert data["os"] == "Linux"
    assert data["duration_s"] > 0
    assert data["tests"] == {"t.m::a": 1.25}

    help_result = subprocess.run(
        ["python3", "-I", "scripts/ci_timing_gate.py", "compare", "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "--baseline-count" in help_result.stdout
