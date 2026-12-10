from __future__ import annotations

from typing import Any

from holon_coherence.ab_testing.parity import _check_structural_parity
from holon_coherence.ab_testing.scorecard import OFFLINE_REPLAY_MODE_LABEL, ABComparisonScorecard, ABTurnMetrics
from holon_coherence.ab_testing.turn_summary import (
    DEFAULT_PROVIDER,
    _extract_baseline_tokens,
    _extract_request_payload,
    mean_or_none,
    parse_recorded_ttft,
    reduction_pct,
)
from holon_coherence.payload_cleaner import JSONContextCleaner
from holon_coherence.providers._common import estimate_chars


def _optimized_token_estimate(baseline_tokens: int, baseline_chars: int, optimized_chars: int) -> int:
    if baseline_chars > 0:
        token_ratio = min(1.0, max(0.0, optimized_chars / baseline_chars))
        return round(baseline_tokens * token_ratio)
    return baseline_tokens


def _is_recorded_cache_hit(tx: dict[str, Any]) -> bool:
    return str(tx.get("cache_action") or tx.get("cache_status") or "").upper() == "HIT"


def _evaluate_single_offline_turn(
    tx: dict[str, Any], cleaner: JSONContextCleaner, round_num: int, idx: int
) -> tuple[ABTurnMetrics | None, float | None, bool]:
    payload_data = _extract_request_payload(tx)
    if payload_data is None:
        return None, None, False

    provider = str(tx.get("provider") or DEFAULT_PROVIDER).lower()
    resp = tx.get("response") or {}
    timing = tx.get("timing") or {}
    turn_id = tx.get("turn_id") or f"r{round_num}-t{idx}"

    baseline_chars = estimate_chars(payload_data)
    baseline_tokens = _extract_baseline_tokens(resp, baseline_chars)

    clean_res = cleaner.process_payload_with_stats(payload_data, provider=provider)
    optimized_payload = clean_res.payload
    optimized_chars = estimate_chars(optimized_payload)

    optimized_tokens = _optimized_token_estimate(baseline_tokens, baseline_chars, optimized_chars)

    tokens_reduced = max(0, baseline_tokens - optimized_tokens)
    turn_reduction_pct = reduction_pct(tokens_reduced, baseline_tokens)
    chars_saved = max(0, baseline_chars - optimized_chars)
    parity = _check_structural_parity(payload_data, optimized_payload)

    ttft_val = parse_recorded_ttft(timing)

    is_cache_hit = _is_recorded_cache_hit(tx)

    turn_metric = ABTurnMetrics(
        turn_id=turn_id,
        provider=provider,
        baseline_input_tokens=baseline_tokens,
        optimized_input_tokens=optimized_tokens,
        tokens_reduced=tokens_reduced,
        reduction_pct=turn_reduction_pct,
        baseline_chars=baseline_chars,
        optimized_chars=optimized_chars,
        chars_saved=chars_saved,
        tool_calls_pruned=clean_res.tool_outputs_omitted,
        cache_control_injected=clean_res.cache_control_injected,
        semantic_parity=parity,
        baseline_ttft_ms=ttft_val,
        optimized_ttft_ms=None,
    )
    return turn_metric, ttft_val, is_cache_hit


def _aggregate_offline_turns(
    turns: list[ABTurnMetrics],
    ttft_samples: list[float],
    total_cache_hits: int,
    rounds: int,
    fail_under: float | None,
) -> ABComparisonScorecard:
    total_base_tokens = sum(t.baseline_input_tokens for t in turns)
    total_opt_tokens = sum(t.optimized_input_tokens for t in turns)
    tokens_reduced = max(0, total_base_tokens - total_opt_tokens)
    token_red_pct = reduction_pct(tokens_reduced, total_base_tokens)

    total_base_chars = sum(t.baseline_chars for t in turns)
    total_opt_chars = sum(t.optimized_chars for t in turns)
    chars_saved = max(0, total_base_chars - total_opt_chars)
    char_red_pct = reduction_pct(chars_saved, total_base_chars)

    hit_rate = (total_cache_hits / len(turns) * 100.0) if turns else 0.0
    all_parity = all(t.semantic_parity for t in turns)
    avg_ttft = mean_or_none(ttft_samples)
    passed = (token_red_pct >= fail_under) if fail_under is not None else True

    return ABComparisonScorecard(
        total_turns=len(turns),
        rounds=rounds,
        mode_label=OFFLINE_REPLAY_MODE_LABEL,
        baseline_input_tokens=total_base_tokens,
        optimized_input_tokens=total_opt_tokens,
        tokens_reduced=tokens_reduced,
        token_reduction_pct=token_red_pct,
        baseline_chars=total_base_chars,
        optimized_chars=total_opt_chars,
        chars_saved=chars_saved,
        char_reduction_pct=char_red_pct,
        tool_calls_pruned=sum(t.tool_calls_pruned for t in turns),
        cache_control_injected=sum(t.cache_control_injected for t in turns),
        cache_hits=total_cache_hits,
        cache_hit_rate=hit_rate,
        baseline_ttft_ms=avg_ttft,
        optimized_ttft_ms=None,
        ttft_delta_ms=None,
        semantic_parity_verified=all_parity,
        passed_threshold=passed,
        threshold_min_reduction_pct=fail_under,
        turn_details=turns,
    )


def evaluate_offline_ab_run(
    transactions: list[dict[str, Any]],
    cleaner: JSONContextCleaner | None = None,
    rounds: int = 1,
    fail_under_reduction: float | None = None,
) -> ABComparisonScorecard:
    if cleaner is None:
        cleaner = JSONContextCleaner(enable_deduplication=True, enable_prompt_caching=True)

    turns: list[ABTurnMetrics] = []
    ttft_samples: list[float] = []
    total_cache_hits = 0

    for round_num in range(1, rounds + 1):
        for idx, tx in enumerate(transactions, 1):
            metric, ttft_val, is_hit = _evaluate_single_offline_turn(tx, cleaner, round_num, idx)
            if metric is not None:
                turns.append(metric)
                if ttft_val is not None:
                    ttft_samples.append(ttft_val)
                if is_hit:
                    total_cache_hits += 1

    return _aggregate_offline_turns(turns, ttft_samples, total_cache_hits, rounds, fail_under_reduction)
