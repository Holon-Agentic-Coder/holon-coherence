from __future__ import annotations

from holon_coherence.commands.address_display import (
    UNREADABLE_ADDRESS,
    displayable_endpoint,
    reads_ambiguously,
)
from holon_coherence.host_local import expand_equivalence_class, parse_local_target
from holon_coherence.local_server_groups import server_name_prefix

__all__ = ["unnameable_local_endpoint_refusal"]


def _has_bracket_free_server_name(local_llm_base: str) -> bool:
    target = parse_local_target(local_llm_base)
    if target is None or target.port is None:
        return False
    spellings = (target, *(spelling for spelling in expand_equivalence_class(target) if spelling != target))
    return any((prefix := server_name_prefix(spelling)) is not None and "[" not in prefix for spelling in spellings)


def _unnameable_reason(local_llm_base: str) -> str | None:
    if reads_ambiguously(local_llm_base):
        return "cannot be read unambiguously"
    target = parse_local_target(local_llm_base)
    if target is None:
        if "@" in local_llm_base:
            return "carries userinfo (a user name or password)"
        return "is not a usable local server endpoint"
    if target.port is None:
        return "has no port"
    if not _has_bracket_free_server_name(local_llm_base):
        return "is a non-loopback IPv6 address that cannot be given a bracket-free server name"
    return None


def unnameable_local_endpoint_refusal(local_llm_base: str | None, *, launcher: str) -> str | None:
    if not local_llm_base or not local_llm_base.strip():
        return None
    reason = _unnameable_reason(local_llm_base)
    if reason is None:
        return None
    shown = displayable_endpoint(local_llm_base)
    subject = (
        f"HOLON_LOCAL_LLM_BASE has {UNREADABLE_ADDRESS}"
        if shown == UNREADABLE_ADDRESS
        else f"HOLON_LOCAL_LLM_BASE '{shown}'"
    )
    lines = [
        f"Error: holon-coherence {launcher} cannot name {subject} because it {reason}.",
        "Nothing was started and nothing was sent.",
    ]
    if shown != UNREADABLE_ADDRESS and shown != local_llm_base:
        lines.append(
            "The value is shown without any user name, password, path, query or fragment, "
            "which are not repeated because they may carry a secret."
        )
    lines.append(
        "Declare a nameable endpoint with an explicit port, no userinfo, and an IPv4 address, "
        "hostname, or loopback address (e.g. HOLON_LOCAL_LLM_BASE=localhost:11434)."
    )
    return "\n".join(lines)
