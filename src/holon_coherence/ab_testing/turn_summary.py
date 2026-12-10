from __future__ import annotations

import contextlib
from typing import Any

from holon_coherence.parsers.tokens import estimate_chars, safe_int
from holon_coherence.providers._common import CHARS_PER_ESTIMATED_TOKEN

DEFAULT_PROVIDER = "anthropic"


def unwrap_request_envelope(raw: Any) -> Any:
    return raw.get("request") if isinstance(raw, dict) and "request" in raw else raw


def reduction_pct(reduced: int, total: int) -> float:
    return (reduced / total * 100.0) if total > 0 else 0.0


def mean_or_none(samples: list[float]) -> float | None:
    return sum(samples) / len(samples) if samples else None


def parse_recorded_ttft(timing: Any) -> float | None:
    ttft_val: float | None = None
    if isinstance(timing, dict) and "ttft_ms" in timing:
        with contextlib.suppress(ValueError, TypeError):
            ttft_val = float(timing["ttft_ms"])
    return ttft_val


def _extract_request_payload(tx: dict[str, Any]) -> dict[str, Any] | None:
    raw_req = tx.get("raw_request") or {}
    payload = unwrap_request_envelope(raw_req)
    if not isinstance(payload, dict) or not payload:
        return None
    return payload


def _extract_baseline_tokens(resp: dict[str, Any], baseline_chars: int) -> int:
    resp_usage = resp.get("usage") if isinstance(resp, dict) else {}
    if isinstance(resp_usage, dict) and ("input_tokens" in resp_usage or "prompt_tokens" in resp_usage):
        return safe_int(resp_usage.get("input_tokens") or resp_usage.get("prompt_tokens"))
    return max(1, baseline_chars // CHARS_PER_ESTIMATED_TOKEN)


def _extract_turn_tokens_and_chars(tx: dict[str, Any], is_baseline: bool) -> tuple[int, int]:
    usage = (tx.get("response") or {}).get("usage") or {}
    raw = (tx.get("raw_request") or {}) if is_baseline else (tx.get("cleaned_request") or tx.get("raw_request") or {})
    chars = estimate_chars(raw)
    if isinstance(usage, dict) and ("input_tokens" in usage or "prompt_tokens" in usage):
        tokens = safe_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
    else:
        tokens = max(1, chars // CHARS_PER_ESTIMATED_TOKEN)
    return tokens, chars


def _extract_recorded_timing(timing: dict[str, Any]) -> tuple[float | None, float | None]:
    ttft: float | None = None
    tps: float | None = None
    if isinstance(timing, dict):
        if timing.get("ttft_ms") is not None:
            with contextlib.suppress(ValueError, TypeError):
                ttft = float(timing["ttft_ms"])
        if timing.get("decode_tps") is not None:
            with contextlib.suppress(ValueError, TypeError):
                tps = float(timing["decode_tps"])
    return ttft, tps
