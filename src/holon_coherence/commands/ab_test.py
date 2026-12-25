from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from typing import Any

from holon_coherence.ab_testing.offline_replay import evaluate_offline_ab_run
from holon_coherence.ab_testing.paired_runs import evaluate_runs
from holon_coherence.ab_testing.scorecard import ABComparisonScorecard, ABRunConfig
from holon_coherence.ab_testing.trace_loading import load_trace_transactions, load_transactions_from_path
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.ab_test_live_replay import (
    run_live_replay_ab_test,
)
from holon_coherence.commands.gateway_bypass_warning import AGY_GATEWAY_PROGRAMS, agy_gateway_bypass_warning
from holon_coherence.commands.local_server_handshake import name_local_server, require_local_server_names
from holon_coherence.commands.unverified_route import (
    shell_command_programs,
    unverified_local_route_refusal,
    unverified_workload_program,
)
from holon_coherence.providers._common import safe_int
from holon_coherence.settings import CoherenceSettings

logger = logging.getLogger(__name__)

PROXY_MODE_TIMEOUT_SECONDS = 3.0

__all__ = [
    "PROXY_MODE_TIMEOUT_SECONDS",
    "handle",
    "handle_ab_test",
    "register",
    "run_workload_ab_test",
    "set_proxy_mode",
]


def set_proxy_mode(mode: str, port: int = 8080, wire_log_dir: str | None = None) -> bool:
    try:
        payload: dict[str, Any] = {"mode": mode}
        if wire_log_dir:
            payload["wire_log_dir"] = wire_log_dir
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/holon/api/mode",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=PROXY_MODE_TIMEOUT_SECONDS) as resp:
            accepted: bool = resp.status == 200
            return accepted
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return False


def run_workload_ab_test(
    config: ABRunConfig,
    proxy_port: int = 8080,
) -> ABComparisonScorecard:
    from holon_coherence.commands.runner import build_proxy_env

    command_str = config.command
    if not command_str:
        raise ValueError("No command specified for workload A/B benchmark.")
    workload_program = next(
        (
            program
            for program in shell_command_programs(command_str)
            if os.path.basename(program) in AGY_GATEWAY_PROGRAMS
        ),
        "",
    )
    local_llm_base = CoherenceSettings.from_env().local_llm_base
    bypass_warning = agy_gateway_bypass_warning(workload_program, os.environ, proxy_port, local_llm_base)
    if bypass_warning:
        print(bypass_warning, file=sys.stderr)

    proxy_url = f"http://127.0.0.1:{proxy_port}"
    with tempfile.TemporaryDirectory(prefix="holon_ab_workload_") as session_dir:
        baseline_dir = os.path.join(session_dir, "baseline")
        optimized_dir = os.path.join(session_dir, "optimized")
        os.makedirs(baseline_dir, exist_ok=True)
        os.makedirs(optimized_dir, exist_ok=True)

        base_env = os.environ.copy()
        proxy_env_vars = build_proxy_env(proxy_url)
        base_env.update(proxy_env_vars)
        if local_llm_base:
            require_local_server_names(proxy_port, started=False)
            for program in shell_command_programs(command_str):
                name_local_server(base_env, program, proxy_port, local_llm_base)

        print("🚀 Running Variant A (Baseline / Control Workload): Real Traffic Interception...")
        set_proxy_mode("baseline", port=proxy_port, wire_log_dir=baseline_dir)
        env_a = base_env.copy()
        env_a["HOLON_PASSIVE_MONITORING"] = "1"
        env_a["WIRE_LOG_DIR"] = baseline_dir
        res_a = subprocess.run(command_str, shell=True, env=env_a)
        if res_a.returncode != 0:
            print(f"⚠️  Baseline workload exited with code {res_a.returncode}", file=sys.stderr)

        print("⚡ Running Variant B (Optimized Workload): Real Traffic Optimization...")
        set_proxy_mode("optimized", port=proxy_port, wire_log_dir=optimized_dir)
        env_b = base_env.copy()
        env_b["HOLON_PASSIVE_MONITORING"] = "0"
        env_b["WIRE_LOG_DIR"] = optimized_dir
        res_b = subprocess.run(command_str, shell=True, env=env_b)
        if res_b.returncode != 0:
            print(f"⚠️  Optimized workload exited with code {res_b.returncode}", file=sys.stderr)

        baseline_txs = load_transactions_from_path(baseline_dir)
        optimized_txs = load_transactions_from_path(optimized_dir)

    return evaluate_runs(
        baseline_transactions=baseline_txs,
        optimized_transactions=optimized_txs,
        rounds=config.rounds,
        fail_under_reduction=config.fail_under_reduction,
        mode_label="Real Intercepted Workload",
    )


def _parse_ab_run_config(args: argparse.Namespace) -> ABRunConfig | None:
    workload_cmd = getattr(args, "workload_cmd", None)
    trace_path = getattr(args, "trace_file", None)
    baseline_path = getattr(args, "baseline", None)
    optimized_path = getattr(args, "optimized", None)
    live = bool(getattr(args, "live", False))
    rounds = safe_int(getattr(args, "rounds", 1), default=1)
    fail_under = getattr(args, "fail_under_reduction", None)
    if fail_under is not None:
        try:
            fail_under = float(fail_under)
        except ValueError:
            print("Error: --fail-under-reduction must be a valid float (e.g. 15.0).", file=sys.stderr)
            return None

    return ABRunConfig(
        command=workload_cmd,
        trace_file=trace_path,
        baseline_path=baseline_path,
        optimized_path=optimized_path,
        live=live,
        rounds=max(1, rounds),
        fail_under_reduction=fail_under,
        output_json=bool(getattr(args, "json", False)),
    )


def _dispatch_trace_file_ab_test(config: ABRunConfig) -> ABComparisonScorecard:
    if not config.trace_file:
        raise ValueError("No trace file specified.")

    transactions = load_trace_transactions(config.trace_file)
    has_baseline = any(t.get("mode") == "baseline" for t in transactions)
    has_optimized = any(t.get("mode") == "optimized" for t in transactions)
    if has_baseline and has_optimized:
        base_txs = [t for t in transactions if t.get("mode") == "baseline"]
        opt_txs = [t for t in transactions if t.get("mode") == "optimized"]
        return evaluate_runs(
            baseline_transactions=base_txs,
            optimized_transactions=opt_txs,
            rounds=config.rounds,
            fail_under_reduction=config.fail_under_reduction,
            mode_label="Real Intercepted Traffic (Mixed Trace)",
        )
    return evaluate_offline_ab_run(
        transactions=transactions,
        rounds=config.rounds,
        fail_under_reduction=config.fail_under_reduction,
    )


def _dispatch_ab_test(config: ABRunConfig) -> ABComparisonScorecard:
    if config.command:
        return run_workload_ab_test(config)

    if config.baseline_path and config.optimized_path:
        base_txs = load_transactions_from_path(config.baseline_path)
        opt_txs = load_transactions_from_path(config.optimized_path)
        return evaluate_runs(
            baseline_transactions=base_txs,
            optimized_transactions=opt_txs,
            rounds=config.rounds,
            fail_under_reduction=config.fail_under_reduction,
            mode_label="Real Intercepted Traffic (Logs)",
        )

    if config.trace_file and config.live:
        return run_live_replay_ab_test(config)

    if config.trace_file:
        return _dispatch_trace_file_ab_test(config)

    raise ValueError("One of --command (-c), --trace-file (-f), or both --baseline and --optimized must be provided.")


def _render_and_gate_ab_test(scorecard: ABComparisonScorecard, config: ABRunConfig) -> int:
    if config.output_json:
        print(json.dumps(scorecard.to_dict(), indent=2))
    else:
        print(scorecard.render_table())

    if not scorecard.passed_threshold:
        print(
            f"\n❌ A/B Test Failed: Reduction {scorecard.token_reduction_pct:.2f}% "
            f"is below required threshold {config.fail_under_reduction:.2f}%.",
            file=sys.stderr,
        )
        return 1

    if not scorecard.semantic_parity_verified:
        print("\n❌ A/B Test Failed: Semantic parity check failed on one or more turns.", file=sys.stderr)
        return 1

    return 0


def _workload_refusal(config: ABRunConfig) -> str | None:
    workload_program = unverified_workload_program(config.command) if config.command else None
    if workload_program is None:
        return None
    local_llm_base = CoherenceSettings.from_env().local_llm_base
    return unverified_local_route_refusal(workload_program, local_llm_base, launcher="ab-test")


def handle_ab_test(args: argparse.Namespace) -> int:
    config = _parse_ab_run_config(args)
    if config is None:
        return 1
    refusal = _workload_refusal(config)
    if refusal:
        print(refusal, file=sys.stderr)
        return 1

    try:
        scorecard = _dispatch_ab_test(config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading trace transactions: {exc}", file=sys.stderr)
        return 1
    except CommandExit:
        raise
    except Exception as exc:  # why: CLI top level reports any benchmark failure as exit 1
        print(f"Error during A/B benchmark execution: {exc}", file=sys.stderr)
        return 1

    return _render_and_gate_ab_test(scorecard, config)


def handle(args: Any) -> int:
    return handle_ab_test(args)


def register(subparsers: Any) -> argparse.ArgumentParser:
    ab_parser: argparse.ArgumentParser = subparsers.add_parser(
        "ab-test",
        help="Run real-traffic A/B benchmark comparing baseline vs optimized runs",
    )
    ab_parser.add_argument(
        "--command",
        "-c",
        dest="workload_cmd",
        default=None,
        help="Command/agent workload to execute twice through proxy with real LLM traffic",
    )
    ab_parser.add_argument(
        "--trace-file",
        "-f",
        default=None,
        help="Path to authentic trace transactions (.jsonl or .json) file",
    )
    ab_parser.add_argument(
        "--live",
        action="store_true",
        help="Replay trace requests as live HTTP traffic through proxy against real upstream LLM endpoints",
    )
    ab_parser.add_argument(
        "--baseline",
        default=None,
        help="Path to authentic baseline wire log file or directory (Variant A)",
    )
    ab_parser.add_argument(
        "--optimized",
        default=None,
        help="Path to authentic optimized wire log file or directory (Variant B)",
    )
    ab_parser.add_argument(
        "--rounds",
        "-n",
        type=int,
        default=1,
        help="Number of evaluation rounds to run (default: 1)",
    )
    ab_parser.add_argument(
        "--fail-under-reduction",
        type=float,
        default=None,
        help="Enforce minimum token reduction percentage gate (e.g. 15.0 for 15%%)",
    )
    ab_parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON comparison scorecard",
    )
    ab_parser.set_defaults(handler=handle, propagates_exit=True)
    return ab_parser
