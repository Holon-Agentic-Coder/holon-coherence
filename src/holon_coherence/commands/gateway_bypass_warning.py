from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from holon_coherence.commands.agent_profiles import agent_profile
from holon_coherence.host_local import is_loopback_host

AGY_LLM_GATEWAY_URL_VARIABLE = "AGY_LLM_GATEWAY_URL"
AGY_GATEWAY_PROGRAMS: frozenset[str] = frozenset(("agy", *agent_profile("agy").binaries))


def _loopback_port(gateway_url: str) -> int | None:
    try:
        parts = urlsplit(gateway_url if "://" in gateway_url else f"http://{gateway_url}")
        explicit_port = parts.port
    except ValueError:
        return None
    if not parts.hostname or not is_loopback_host(parts.hostname):
        return None
    if explicit_port is not None:
        return explicit_port
    return 443 if parts.scheme == "https" else 80


def agy_gateway_bypass_warning(
    program: str, calling_env: Mapping[str, str], proxy_port: int, local_llm_base: str | None
) -> str | None:
    if local_llm_base or os.path.basename(program) not in AGY_GATEWAY_PROGRAMS:
        return None
    gateway_url = calling_env.get(AGY_LLM_GATEWAY_URL_VARIABLE, "").strip()
    gateway_port = _loopback_port(gateway_url) if gateway_url else None
    if gateway_port is None or gateway_port == proxy_port:
        return None
    return (
        f"⚠️  {AGY_LLM_GATEWAY_URL_VARIABLE} {gateway_url} is a loopback address, so agy sends model requests to it "
        f"directly and they bypass the holon-coherence proxy on port {proxy_port}. "
        f"Unset {AGY_LLM_GATEWAY_URL_VARIABLE}, or declare the server with "
        "--local-llm-base <host:port> --model <id> so requests go through the proxy."
    )
