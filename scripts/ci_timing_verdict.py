from __future__ import annotations

import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

try:
    from scripts.ci_timing_record import TimingRecord
except ModuleNotFoundError:
    from ci_timing_record import TimingRecord  # type: ignore[no-redef]

ACCEPT_LABEL = "timing-regression-accepted"


@dataclass(frozen=True)
class Skip:
    message: str


@dataclass
class Verdict:
    status: Literal["pass", "warn", "fail"]
    messages: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def rolling_median(values: list[float]) -> float:
    return statistics.median(values)


def check_ceiling(duration: float, ceiling: float) -> str | None:
    if duration <= ceiling:
        return None
    return f"duration {duration:.0f} s exceeds the absolute ceiling of {ceiling:.0f} s"


def check_relative(
    duration: float, baseline: list[float], count: int, tolerance: float, min_delta: float
) -> str | Skip | None:
    if len(baseline) < count:
        return Skip(f"relative check skipped: only {len(baseline)} of {count} main records; ceiling only")
    median = rolling_median(baseline[:count])
    delta = duration - median
    if duration <= median * (1 + tolerance) or delta <= min_delta:
        return None
    return (
        f"duration {duration:.0f} s is {delta / median:+.0%} ({delta:+.0f} s) over the rolling median {median:.0f} s"
        f" of the last {count} main records; fails when more than {tolerance:.0%} and more than {min_delta:.0f} s"
    )


def _relative_verdict(relative: str | Skip | None, accepted: bool, accept_label: str) -> Verdict:
    if relative is None:
        return Verdict("pass")
    if isinstance(relative, Skip):
        return Verdict("pass", notices=[relative.message])
    if accepted:
        return Verdict("warn", [f"{relative}; accepted by the pull-request label '{accept_label}'"])
    return Verdict("fail", [relative])


def decide(  # noqa: PLR0913
    duration: float,
    baseline: list[float],
    *,
    count: int,
    tolerance: float,
    min_delta: float,
    ceiling: float,
    accepted: bool,
    accept_label: str = ACCEPT_LABEL,
) -> Verdict:
    verdict = _relative_verdict(check_relative(duration, baseline, count, tolerance, min_delta), accepted, accept_label)
    ceiling_failure = check_ceiling(duration, ceiling)
    if ceiling_failure:
        verdict = Verdict("fail", [ceiling_failure, *verdict.messages], verdict.notices)
    return verdict


@dataclass(frozen=True)
class Offender:
    test: str
    baseline: float
    current: float

    @property
    def delta(self) -> float:
        return self.current - self.baseline


def _test_median(test: str, records: list[TimingRecord]) -> float | None:
    times = [record.tests[test] for record in records if test in record.tests]
    return rolling_median(times) if times else None


def test_offenders(
    current: Mapping[str, float],
    baseline_records: list[TimingRecord],
    *,
    tolerance: float = 0.5,
    min_delta: float = 5.0,
    limit: int = 10,
) -> list[Offender]:
    offenders = []
    for test, seconds in current.items():
        median = _test_median(test, baseline_records)
        if median is not None and seconds > median * (1 + tolerance) and seconds - median > min_delta:
            offenders.append(Offender(test, median, seconds))
    return sorted(offenders, key=lambda offender: offender.delta, reverse=True)[:limit]


test_offenders.__test__ = False  # type: ignore[attr-defined]


def count_new_tests(current: Mapping[str, float], baseline_records: list[TimingRecord]) -> int:
    return sum(1 for test in current if _test_median(test, baseline_records) is None)


def format_offenders(offenders: list[Offender], tolerance: float = 0.5, min_delta: float = 5.0) -> list[str]:
    if not offenders:
        return [f"no test grew by more than {tolerance:.0%} and {min_delta:.0f} s"]
    width = max(len(offender.test) for offender in offenders)
    lines = [f"{'test':<{width}}  {'median':>8}  {'current':>8}  {'delta':>8}  {'change':>7}"]
    for o in offenders:
        change = f"{o.delta / o.baseline:+.0%}" if o.baseline else "n/a"
        lines.append(f"{o.test:<{width}}  {o.baseline:>7.1f}s  {o.current:>7.1f}s  {o.delta:>+7.1f}s  {change:>7}")
    return lines
