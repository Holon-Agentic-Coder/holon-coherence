from __future__ import annotations

from holon_coherence.commands.address_display import (
    UNREADABLE_ADDRESS,
    displayable_endpoint,
    reads_ambiguously,
)
from holon_coherence.host_local import expand_equivalence_class, parse_local_target
from holon_coherence.local_server_groups import server_name_prefix

__all__ = ["unnameable_local_endpoint_refusal"]


def _unusable_refusal(local_llm_base: str, launcher: str) -> str:
    shown = displayable_endpoint(local_llm_base)
    if "@" in local_llm_base or reads_ambiguously(local_llm_base):
        lines = [
            f"Error: HOLON_LOCAL_LLM_BASE carries user info or cannot be read unambiguously, so "
            f"`holon-coherence {launcher}` cannot name it."
        ]
        if shown != UNREADABLE_ADDRESS:
            lines.append(
                f"The address without user info, path, query, or fragment is '{shown}'; "
                "those parts are omitted because they may carry a secret."
            )
        lines.append("Nothing was started and nothing was sent.")
        lines.append("Leave out user info and declare host:port, for example HOLON_LOCAL_LLM_BASE=localhost:11434.")
        return "\n".join(lines)
    label = UNREADABLE_ADDRESS if shown == UNREADABLE_ADDRESS else f"'{shown}'"
    return (
        f"Error: HOLON_LOCAL_LLM_BASE {label} is not a usable endpoint, so "
        f"`holon-coherence {launcher}` cannot name it.\n"
        "Nothing was started and nothing was sent.\n"
        "Declare host:port or a base URL with a port, for example HOLON_LOCAL_LLM_BASE=localhost:11434."
    )


def unnameable_local_endpoint_refusal(local_llm_base: str | None, *, launcher: str = "run") -> str | None:
    if not local_llm_base:
        return None
    target = parse_local_target(local_llm_base)
    if target is None or reads_ambiguously(local_llm_base) or "@" in local_llm_base:
        return _unusable_refusal(local_llm_base, launcher)
    shown = displayable_endpoint(local_llm_base)
    if target.port is None:
        host_example = f"[{target.host}]" if ":" in target.host else target.host
        return (
            f"Error: HOLON_LOCAL_LLM_BASE '{shown}' has no port and cannot be named, so "
            f"`holon-coherence {launcher}` cannot route a session to it safely.\n"
            "Nothing was started and nothing was sent.\n"
            f"Declare the endpoint with a port, for example HOLON_LOCAL_LLM_BASE={host_example}:11434."
        )
    spellings = (target, *(spelling for spelling in expand_equivalence_class(target) if spelling != target))
    # why: a harness client may percent-encode brackets in an IPv6 path segment, which the proxy refuses
    if any((prefix := server_name_prefix(spelling)) is not None and "[" not in prefix for spelling in spellings):
        return None
    if ":" in target.host:
        return (
            f"Error: HOLON_LOCAL_LLM_BASE '{shown}' is a non-loopback IPv6 endpoint and cannot be named "
            f"in a local server path, so `holon-coherence {launcher}` cannot route a session to it safely.\n"
            "Nothing was started and nothing was sent.\n"
            "Declare a host name or IPv4 address with a port (e.g. HOLON_LOCAL_LLM_BASE=localhost:11434), "
            "or use `holon-coherence <agent>` when it is the only declared server."
        )
    return (
        f"Error: HOLON_LOCAL_LLM_BASE '{shown}' cannot be named in a local server path.\n"
        "Nothing was started and nothing was sent."
    )
