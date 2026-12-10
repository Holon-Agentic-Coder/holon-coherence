from __future__ import annotations

from typing import Any

from holon_coherence.ab_testing.parity import _verify_paired_semantic_parity
from holon_coherence.ab_testing.scorecard import REAL_TRAFFIC_MODE_LABEL, ABComparisonScorecard, ABTurnMetrics
from holon_coherence.ab_testing.turn_summary import (
    DEFAULT_PROVIDER,
    _extract_recorded_timing,
    _extract_turn_tokens_and_chars,
    reduction_pct,
)
from holon_coherence.providers._common import safe_int


def _pair_baseline_and_optimized_runs(
    base_txs: list[dict[str, Any]], opt_txs: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    base_list = [tx for tx in base_txs if tx.get("mode") != "optimized"] or base_txs
    opt_list = [tx for tx in opt_txs if tx.get("mode") != "baseline"] or opt_txs
    if not base_list or not opt_list:
        raise ValueError("Cannot evaluate A/B test with zero paired turns between baseline and optimized runs.")
    return base_list, opt_list


def _paired_turn_identity(
    base_tx: dict[str, Any], opt_tx: dict[str, Any], round_num: int, idx: int
) -> tuple[str, str | int]:
    provider = str(opt_tx.get("provider") or base_tx.get("provider") or DEFAULT_PROVIDER).lower()
    turn_id = opt_tx.get("turn_id") or base_tx.get("turn_id") or f"r{round_num}-t{idx + 1}"
    return provider, turn_id


def _paired_delta_counts(opt_tx: dict[str, Any]) -> tuple[int, int]:
    delta = opt_tx.get("delta") or {}
    pruned = safe_int(delta.get("tool_outputs_omitted") or delta.get("tool_calls_pruned"))
    injected = safe_int(delta.get("cache_control_injected"))
    return pruned, injected


def _is_paired_cache_hit(opt_tx: dict[str, Any]) -> bool:
    opt_usage = (opt_tx.get("response") or {}).get("usage") or {}
    cache_action = str(opt_tx.get("cache_action") or "").upper()
    return cache_action == "HIT" or safe_int(opt_usage.get("cache_read_input_tokens")) > 0


def _evaluate_paired_turn(
    base_tx: dict[str, Any], opt_tx: dict[str, Any], round_num: int, idx: int
) -> tuple[ABTurnMetrics, dict[str, Any]]:
    provider, turn_id = _paired_turn_identity(base_tx, opt_tx, round_num, idx)

    base_tokens, base_chars = _extract_turn_tokens_and_chars(base_tx, is_baseline=True)
    opt_tokens, opt_chars = _extract_turn_tokens_and_chars(opt_tx, is_baseline=False)

    tokens_reduced = max(0, base_tokens - opt_tokens)
    turn_reduction_pct = reduction_pct(tokens_reduced, base_tokens)
    chars_saved = max(0, base_chars - opt_chars)

    pruned, injected = _paired_delta_counts(opt_tx)

    is_hit = _is_paired_cache_hit(opt_tx)

    base_ttft, base_tps = _extract_recorded_timing(base_tx.get("timing") or {})
    opt_ttft, opt_tps = _extract_recorded_timing(opt_tx.get("timing") or {})
    parity = _verify_paired_semantic_parity(base_tx, opt_tx)

    metric = ABTurnMetrics(
        turn_id=turn_id,
        provider=provider,
        baseline_input_tokens=base_tokens,
        optimized_input_tokens=opt_tokens,
        tokens_reduced=tokens_reduced,
        reduction_pct=turn_reduction_pct,
        baseline_chars=base_chars,
        optimized_chars=opt_chars,
        chars_saved=chars_saved,
        tool_calls_pruned=pruned,
        cache_control_injected=injected,
        semantic_parity=parity,
        baseline_ttft_ms=base_ttft,
        optimized_ttft_ms=opt_ttft,
    )
    samples = {
        "is_hit": is_hit,
        "base_ttft": base_ttft,
        "opt_ttft": opt_ttft,
        "base_tps": base_tps,
        "opt_tps": opt_tps,
    }
    return metric, samples


def _apply_token_totals(scorecard: ABComparisonScorecard, turns: list[ABTurnMetrics]) -> None:
    total_base_toks = sum(t.baseline_input_tokens for t in turns)
    total_opt_toks = sum(t.optimized_input_tokens for t in turns)
    scorecard.total_turns = len(turns)
    scorecard.baseline_input_tokens = total_base_toks
    scorecard.optimized_input_tokens = total_opt_toks
    scorecard.tokens_reduced = max(0, total_base_toks - total_opt_toks)
    scorecard.token_reduction_pct = reduction_pct(scorecard.tokens_reduced, total_base_toks)


def _apply_char_totals(scorecard: ABComparisonScorecard, turns: list[ABTurnMetrics]) -> None:
    total_base_c = sum(t.baseline_chars for t in turns)
    total_opt_c = sum(t.optimized_chars for t in turns)
    scorecard.baseline_chars = total_base_c
    scorecard.optimized_chars = total_opt_c
    scorecard.chars_saved = max(0, total_base_c - total_opt_c)
    scorecard.char_reduction_pct = reduction_pct(scorecard.chars_saved, total_base_c)


def _apply_turn_counters(scorecard: ABComparisonScorecard, turns: list[ABTurnMetrics], cache_hits: int) -> None:
    scorecard.tool_calls_pruned = sum(t.tool_calls_pruned for t in turns)
    scorecard.cache_control_injected = sum(t.cache_control_injected for t in turns)
    scorecard.cache_hits = cache_hits
    scorecard.cache_hit_rate = (cache_hits / len(turns) * 100.0) if turns else 0.0
    scorecard.semantic_parity_verified = all(t.semantic_parity for t in turns)
    scorecard.turn_details = turns


def _apply_timing_averages(scorecard: ABComparisonScorecard, samples: dict[str, list[float]]) -> None:
    b_ttft, o_ttft = samples.get("base_ttft", []), samples.get("opt_ttft", [])
    if b_ttft:
        scorecard.baseline_ttft_ms = sum(b_ttft) / len(b_ttft)
    if o_ttft:
        scorecard.optimized_ttft_ms = sum(o_ttft) / len(o_ttft)
    if scorecard.baseline_ttft_ms is not None and scorecard.optimized_ttft_ms is not None:
        scorecard.ttft_delta_ms = scorecard.baseline_ttft_ms - scorecard.optimized_ttft_ms

    b_tps, o_tps = samples.get("base_tps", []), samples.get("opt_tps", [])
    if b_tps:
        scorecard.baseline_decode_tps = sum(b_tps) / len(b_tps)
    if o_tps:
        scorecard.optimized_decode_tps = sum(o_tps) / len(o_tps)


def _aggregate_dual_scorecard(
    scorecard: ABComparisonScorecard,
    turns: list[ABTurnMetrics],
    samples: dict[str, list[float]],
    cache_hits: int,
    fail_under: float | None,
) -> None:
    _apply_token_totals(scorecard, turns)
    _apply_char_totals(scorecard, turns)
    _apply_turn_counters(scorecard, turns, cache_hits)
    _apply_timing_averages(scorecard, samples)
    scorecard.passed_threshold = (scorecard.token_reduction_pct >= fail_under) if fail_under is not None else True


def evaluate_runs(
    baseline_transactions: list[dict[str, Any]],
    optimized_transactions: list[dict[str, Any]],
    rounds: int = 1,
    fail_under_reduction: float | None = None,
    mode_label: str = REAL_TRAFFIC_MODE_LABEL,
) -> ABComparisonScorecard:
    base_list, opt_list = _pair_baseline_and_optimized_runs(baseline_transactions, optimized_transactions)
    num_turns = min(len(base_list), len(opt_list))

    scorecard = ABComparisonScorecard(
        rounds=rounds,
        threshold_min_reduction_pct=fail_under_reduction,
        mode_label=mode_label,
    )
    turn_metrics: list[ABTurnMetrics] = []
    timing_samples: dict[str, list[float]] = {
        "base_ttft": [],
        "opt_ttft": [],
        "base_tps": [],
        "opt_tps": [],
    }
    total_cache_hits = 0

    for round_num in range(1, rounds + 1):
        for idx in range(num_turns):
            metric, samples = _evaluate_paired_turn(base_list[idx], opt_list[idx], round_num, idx)
            turn_metrics.append(metric)
            if samples["is_hit"]:
                total_cache_hits += 1
            for key in ("base_ttft", "opt_ttft", "base_tps", "opt_tps"):
                val = samples.get(key)
                if val is not None:
                    timing_samples[key].append(val)

    _aggregate_dual_scorecard(scorecard, turn_metrics, timing_samples, total_cache_hits, fail_under_reduction)
    return scorecard
