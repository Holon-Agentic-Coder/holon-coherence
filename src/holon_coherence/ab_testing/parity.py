from __future__ import annotations

from typing import Any

from holon_coherence.ab_testing.turn_summary import unwrap_request_envelope


def _last_roles_match(orig_msgs: Any, opt_msgs: Any) -> bool:
    if not (isinstance(orig_msgs, list) and isinstance(opt_msgs, list) and orig_msgs and opt_msgs):
        return True
    last_orig = orig_msgs[-1]
    last_opt = opt_msgs[-1]
    return not (
        isinstance(last_orig, dict) and isinstance(last_opt, dict) and last_orig.get("role") != last_opt.get("role")
    )


def _messages_parity(orig_payload: dict[str, Any], opt_payload: dict[str, Any]) -> bool:
    if "messages" not in opt_payload:
        return False
    orig_msgs = orig_payload["messages"]
    opt_msgs = opt_payload["messages"]
    if bool(orig_msgs) != bool(opt_msgs):
        return False
    return _last_roles_match(orig_msgs, opt_msgs)


def _check_structural_parity(orig_payload: dict[str, Any], opt_payload: dict[str, Any]) -> bool:
    if "messages" in orig_payload:
        return _messages_parity(orig_payload, opt_payload)
    return not ("contents" in orig_payload and "contents" not in opt_payload)


def _paired_statuses_ok(base_tx: dict[str, Any], opt_tx: dict[str, Any]) -> bool:
    base_status = (base_tx.get("response") or {}).get("status", 200)
    opt_status = (opt_tx.get("response") or {}).get("status", 200)
    return not (base_status not in (200, None) or opt_status not in (200, None))


def _paired_payload_keys_preserved(base_tx: dict[str, Any], opt_tx: dict[str, Any]) -> bool:
    base_raw = base_tx.get("raw_request") or {}
    opt_raw = opt_tx.get("cleaned_request") or opt_tx.get("raw_request") or {}
    base_p = unwrap_request_envelope(base_raw)
    opt_p = unwrap_request_envelope(opt_raw)
    if not (isinstance(base_p, dict) and isinstance(opt_p, dict)):
        return True
    if "messages" in base_p and "messages" not in opt_p:
        return False
    return not ("contents" in base_p and "contents" not in opt_p)


def _verify_paired_semantic_parity(base_tx: dict[str, Any], opt_tx: dict[str, Any]) -> bool:
    return _paired_statuses_ok(base_tx, opt_tx) and _paired_payload_keys_preserved(base_tx, opt_tx)
