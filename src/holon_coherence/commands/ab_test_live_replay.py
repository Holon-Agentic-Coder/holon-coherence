from __future__ import annotations

import contextlib
import http.client
import json
import time
import urllib.parse
from typing import Any

from holon_coherence.ab_testing.paired_runs import evaluate_runs
from holon_coherence.ab_testing.scorecard import ABComparisonScorecard, ABRunConfig
from holon_coherence.ab_testing.trace_loading import load_trace_transactions

DEFAULT_REPLAY_ENDPOINT = "https://api.anthropic.com/v1/messages"
DEFAULT_REPLAY_HOST = "api.anthropic.com"
DEFAULT_REPLAY_PROVIDER = "anthropic"

__all__ = [
    "DEFAULT_REPLAY_ENDPOINT",
    "DEFAULT_REPLAY_HOST",
    "DEFAULT_REPLAY_PROVIDER",
    "run_live_replay_ab_test",
]


def _prepare_live_replay_request(tx: dict[str, Any]) -> dict[str, Any] | None:
    raw_req = tx.get("raw_request") or {}
    payload = raw_req.get("request") if isinstance(raw_req, dict) and "request" in raw_req else raw_req
    if not isinstance(payload, dict) or not payload:
        return None

    endpoint = tx.get("endpoint") or DEFAULT_REPLAY_ENDPOINT
    parsed = urllib.parse.urlparse(endpoint if "://" in endpoint else f"http://{endpoint}")
    headers = tx.get("headers") or {}
    clean_headers: dict[str, str] = {
        k: str(v) for k, v in headers.items() if not k.lower().startswith("content-length")
    }
    clean_headers["Host"] = parsed.netloc or DEFAULT_REPLAY_HOST
    clean_headers["Content-Type"] = "application/json"
    return {"payload": payload, "endpoint": endpoint, "headers": clean_headers}


def _dispatch_proxy_http_turn(
    req_info: dict[str, Any],
    mode: str,
    proxy_port: int,
    timeout: float,
) -> tuple[int, dict[str, Any], float]:
    headers = dict(req_info["headers"])
    headers["X-Holon-Mode"] = mode
    req_bytes = json.dumps(req_info["payload"]).encode("utf-8")
    t0 = time.perf_counter()
    conn = http.client.HTTPConnection("127.0.0.1", proxy_port, timeout=timeout)
    try:
        conn.request("POST", req_info["endpoint"], body=req_bytes, headers=headers)
        resp = conn.getresponse()
        resp_body = resp.read()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        resp_json: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            resp_json = json.loads(resp_body)
        return resp.status, resp_json.get("usage", {}), elapsed_ms
    finally:
        conn.close()


def _execute_live_turn(
    tx: dict[str, Any],
    idx: int,
    proxy_port: int,
    timeout: float,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    req_info = _prepare_live_replay_request(tx)
    if req_info is None:
        return None, None

    turn_id = tx.get("turn_id") or f"live-t{idx}"
    provider = tx.get("provider") or DEFAULT_REPLAY_PROVIDER

    base_status, base_usage, t_base = _dispatch_proxy_http_turn(req_info, "baseline", proxy_port, timeout)
    base_tx = {
        "turn_id": turn_id,
        "provider": provider,
        "mode": "baseline",
        "raw_request": req_info["payload"],
        "response": {"status": base_status, "usage": base_usage},
        "timing": {"ttft_ms": round(t_base, 2)},
    }

    opt_status, opt_usage, t_opt = _dispatch_proxy_http_turn(req_info, "optimized", proxy_port, timeout)
    opt_tx = {
        "turn_id": turn_id,
        "provider": provider,
        "mode": "optimized",
        "raw_request": req_info["payload"],
        "cleaned_request": req_info["payload"],
        "response": {"status": opt_status, "usage": opt_usage},
        "timing": {"ttft_ms": round(t_opt, 2)},
    }
    return base_tx, opt_tx


def run_live_replay_ab_test(
    config: ABRunConfig,
    proxy_port: int = 8080,
) -> ABComparisonScorecard:
    if not config.trace_file:
        raise ValueError("No trace file specified for live replay.")

    raw_txs = load_trace_transactions(config.trace_file)
    baseline_txs: list[dict[str, Any]] = []
    optimized_txs: list[dict[str, Any]] = []

    for idx, tx in enumerate(raw_txs, 1):
        base_tx, opt_tx = _execute_live_turn(tx, idx, proxy_port, config.timeout)
        if base_tx is not None and opt_tx is not None:
            baseline_txs.append(base_tx)
            optimized_txs.append(opt_tx)

    return evaluate_runs(
        baseline_transactions=baseline_txs,
        optimized_transactions=optimized_txs,
        rounds=config.rounds,
        fail_under_reduction=config.fail_under_reduction,
        mode_label="Real Intercepted Traffic (Live Proxy Replay)",
    )
