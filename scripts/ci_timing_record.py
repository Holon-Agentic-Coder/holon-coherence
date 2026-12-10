from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, TypeGuard

SCHEMA = 1
RECORD_FILE = "timing.json"


def notice(message: str) -> None:
    print(annotation("notice", message))


def annotation(level: str, message: str) -> str:
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{level}::{escaped}"


@dataclass
class TimingRecord:
    workflow: str
    job: str
    os: str
    duration_s: float
    started_at: float
    finished_at: float
    sha: str = ""
    run_id: str = ""
    tests: dict[str, float] = field(default_factory=dict)
    schema: int = SCHEMA

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> TimingRecord | None:
        data = json.loads(text)
        if not isinstance(data, dict):
            notice("ignoring timing record that is not a JSON object")
            return None
        if data.get("schema") != SCHEMA:
            notice(f"ignoring timing record with unknown schema {data.get('schema')!r}")
            return None
        if not _valid_values(data):
            notice("ignoring timing record with a non-numeric duration or test time")
            return None
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})


def _finite_number(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_values(data: Mapping[str, Any]) -> bool:
    duration, tests = data.get("duration_s"), data.get("tests", {})
    if not (_finite_number(duration) and duration > 0 and isinstance(tests, dict)):
        return False
    return all(isinstance(name, str) and _finite_number(seconds) for name, seconds in tests.items())


def artefact_name(job: str, os_name: str) -> str:
    return f"ci-timing-{job}-{os_name}"


def parse_junit(text: str) -> dict[str, float]:
    times: dict[str, float] = {}
    for case in ET.fromstring(text).iter("testcase"):
        key = f"{case.get('classname', '')}::{case.get('name', '')}"
        times[key] = times.get(key, 0.0) + float(case.get("time") or 0)
    return times


def read_junit(path: Path | None) -> dict[str, float]:
    if path is None:
        return {}
    try:
        return parse_junit(path.read_text(encoding="utf-8"))
    except (OSError, ET.ParseError, ValueError) as exc:
        notice(f"JUnit report {path} could not be read ({exc}); per-test times omitted")
        return {}


def build_record(args: argparse.Namespace, now: float, env: Mapping[str, str]) -> TimingRecord:
    return TimingRecord(
        workflow=args.workflow,
        job=args.job,
        os=args.os_name,
        duration_s=round(now - args.started_at, 1),
        started_at=args.started_at,
        finished_at=now,
        sha=env.get("GITHUB_SHA", ""),
        run_id=env.get("GITHUB_RUN_ID", ""),
        tests=read_junit(args.junit),
    )


def write_record(record: TimingRecord, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / RECORD_FILE
    path.write_text(record.to_json() + "\n", encoding="utf-8")
    return path
