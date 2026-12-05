from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from pathlib import Path

from holon_coherence.benchmark.held_out_suite import run_held_out_suite
from holon_coherence.benchmark.pass_at_1 import utc_now, write_report

_COMMIT_SHA_PATTERN = re.compile(r"[0-9a-fA-F]{7,40}")


def commit_sha(value: str) -> str:
    if not _COMMIT_SHA_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError(f"commit sha must be 7-40 hex characters, got {value!r}")
    return value.lower()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m holon_coherence.benchmark")
    parser.add_argument("--commit-sha", required=True, type=commit_sha)
    parser.add_argument("--out", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    write_report(run_held_out_suite(args.commit_sha, utc_now), args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
