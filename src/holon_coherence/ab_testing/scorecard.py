from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SCORECARD_BORDER_WIDTH = 68
REAL_TRAFFIC_MODE_LABEL = "Real Intercepted Traffic"
OFFLINE_REPLAY_MODE_LABEL = "Offline Differential Replay (Trace File)"


@dataclass
class ABRunConfig:
    trace_file: str | None = None
    command: str | None = None
    baseline_path: str | None = None
    optimized_path: str | None = None
    live: bool = False
    rounds: int = 1
    fail_under_reduction: float | None = None
    output_json: bool = False
    timeout: float = 30.0


AbRun = ABRunConfig


@dataclass
class ABTurnMetrics:
    turn_id: str | int
    provider: str
    baseline_input_tokens: int
    optimized_input_tokens: int
    tokens_reduced: int
    reduction_pct: float
    baseline_chars: int
    optimized_chars: int
    chars_saved: int
    tool_calls_pruned: int
    cache_control_injected: int
    semantic_parity: bool
    baseline_ttft_ms: float | None = None
    optimized_ttft_ms: float | None = None


@dataclass
class ABComparisonScorecard:
    total_turns: int = 0
    rounds: int = 1
    mode_label: str = REAL_TRAFFIC_MODE_LABEL
    baseline_input_tokens: int = 0
    optimized_input_tokens: int = 0
    tokens_reduced: int = 0
    token_reduction_pct: float = 0.0
    baseline_chars: int = 0
    optimized_chars: int = 0
    chars_saved: int = 0
    char_reduction_pct: float = 0.0
    tool_calls_pruned: int = 0
    cache_control_injected: int = 0
    cache_hits: int = 0
    cache_hit_rate: float = 0.0
    baseline_ttft_ms: float | None = None
    optimized_ttft_ms: float | None = None
    ttft_delta_ms: float | None = None
    baseline_decode_tps: float | None = None
    optimized_decode_tps: float | None = None
    semantic_parity_verified: bool = True
    passed_threshold: bool = True
    threshold_min_reduction_pct: float | None = None
    turn_details: list[ABTurnMetrics] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": {
                "mode": self.mode_label,
                "total_turns": self.total_turns,
                "rounds": self.rounds,
                "baseline_input_tokens": self.baseline_input_tokens,
                "optimized_input_tokens": self.optimized_input_tokens,
                "tokens_reduced": self.tokens_reduced,
                "token_reduction_pct": round(self.token_reduction_pct, 2),
                "baseline_chars": self.baseline_chars,
                "optimized_chars": self.optimized_chars,
                "chars_saved": self.chars_saved,
                "char_reduction_pct": round(self.char_reduction_pct, 2),
                "tool_calls_pruned": self.tool_calls_pruned,
                "cache_control_injected": self.cache_control_injected,
                "cache_hits": self.cache_hits,
                "cache_hit_rate": round(self.cache_hit_rate, 2),
                "baseline_ttft_ms": round(self.baseline_ttft_ms, 2) if self.baseline_ttft_ms is not None else None,
                "optimized_ttft_ms": round(self.optimized_ttft_ms, 2) if self.optimized_ttft_ms is not None else None,
                "ttft_delta_ms": round(self.ttft_delta_ms, 2) if self.ttft_delta_ms is not None else None,
                "baseline_decode_tps": (
                    round(self.baseline_decode_tps, 2) if self.baseline_decode_tps is not None else None
                ),
                "optimized_decode_tps": (
                    round(self.optimized_decode_tps, 2) if self.optimized_decode_tps is not None else None
                ),
                "semantic_parity_verified": self.semantic_parity_verified,
                "passed_threshold": self.passed_threshold,
                "threshold_min_reduction_pct": self.threshold_min_reduction_pct,
            },
            "turns": [asdict(t) for t in self.turn_details],
        }

    def _format_ttft_comparison_lines(self) -> list[str]:
        if self.baseline_ttft_ms is not None and self.optimized_ttft_ms is not None:
            delta = (
                self.ttft_delta_ms
                if self.ttft_delta_ms is not None
                else (self.baseline_ttft_ms - self.optimized_ttft_ms)
            )
            pct = (
                ((self.baseline_ttft_ms - self.optimized_ttft_ms) / self.baseline_ttft_ms * 100.0)
                if self.baseline_ttft_ms > 0
                else 0.0
            )
            delta_sign = "-" if delta <= 0 else "+"
            base_ms = f"{self.baseline_ttft_ms:.1f}ms"
            opt_ms = f"{self.optimized_ttft_ms:.1f}ms"
            faster_str = f" ({pct:.1f}% faster)" if pct >= 0 else ""
            return [
                f"  ⏱️  Avg TTFT:                   Baseline: {base_ms} | Optimized: {opt_ms}",
                f"  ⚡ TTFT Delta:                  {delta_sign}{abs(delta):.1f}ms{faster_str}",
            ]
        if self.baseline_ttft_ms is not None:
            base_ms = f"{self.baseline_ttft_ms:.1f}ms"
            return [f"  ⏱️  Baseline TTFT (Recorded):    {base_ms} (Variant B: offline evaluation)"]
        return []

    def _format_ci_reduction_gate_lines(self, thin_sep: str) -> list[str]:
        if self.threshold_min_reduction_pct is None:
            return []
        status_str = "✅ PASSED" if self.passed_threshold else "❌ FAILED"
        req_str = f">={self.threshold_min_reduction_pct:.2f}%"
        gate_line = (
            f"  🎯 CI Reduction Gate:           {status_str} "
            f"(Observed: {self.token_reduction_pct:.2f}% | Required: {req_str})"
        )
        return [thin_sep, gate_line]

    def render_table(self) -> str:
        sep = "=" * SCORECARD_BORDER_WIDTH
        thin_sep = "-" * SCORECARD_BORDER_WIDTH
        lines = [
            sep,
            "               HOLON COHERENCE A/B BENCHMARK SCORECARD",
            f"  Source: {self.mode_label}",
            "  Variant A: Baseline (Control)  vs  Variant B: Optimized",
            sep,
            f"  📊 Total Evaluated Turns:       {self.total_turns} across {self.rounds} round(s)",
            f"  📥 Baseline Input Tokens:       {self.baseline_input_tokens:,}",
            f"  ⚡ Optimized Input Tokens:      {self.optimized_input_tokens:,}",
            f"  🎯 Net Tokens Reduced:          {self.tokens_reduced:,} ({self.token_reduction_pct:.2f}% reduction)",
            f"  💾 Characters Saved:            {self.chars_saved:,} ({self.char_reduction_pct:.2f}%)",
            f"  🔧 Tool Calls Pruned / Omitted: {self.tool_calls_pruned}",
            f"  🏷️  Prompt Cache Breakpoints:   {self.cache_control_injected} injected",
        ]

        if self.cache_hits > 0:
            hit_str = f"{self.cache_hits} hits / {self.total_turns} turns"
            lines.append(f"  🎯 Cache Hit Rate:              {self.cache_hit_rate:.1f}% ({hit_str})")

        lines.append(thin_sep)
        lines.extend(self._format_ttft_comparison_lines())

        if self.baseline_decode_tps is not None and self.optimized_decode_tps is not None:
            base_tps = f"{self.baseline_decode_tps:.1f} t/s"
            opt_tps = f"{self.optimized_decode_tps:.1f} t/s"
            lines.append(f"  🚀 Decode Throughput:           Baseline: {base_tps} | Optimized: {opt_tps}")

        if self.semantic_parity_verified:
            parity_str = "✅ PASSED (Structural Checks)"
        else:
            parity_str = "❌ FAILED (Discrepancy Detected)"
        lines.append(f"  🔍 Structural Parity Check:     {parity_str}")

        lines.extend(self._format_ci_reduction_gate_lines(thin_sep))
        lines.append(sep)
        return "\n".join(lines)

    def format_console(self) -> str:
        return self.render_table()


AbEvaluation = ABComparisonScorecard
