from __future__ import annotations

import os
from collections.abc import Mapping

from holon_coherence.commands.address_display import displayable_address, split_user_address
from holon_coherence.commands.agent_profiles import agent_profile
from holon_coherence.commands.unverified_route import named_program
from holon_coherence.commands.workload_command import text_without_comments
from holon_coherence.host_local import is_loopback_host

AGY_LLM_GATEWAY_URL_VARIABLE = "AGY_LLM_GATEWAY_URL"
AGY_GATEWAY_PROGRAMS: frozenset[str] = frozenset(("agy", *agent_profile("agy").binaries))
PROXY_HOSTS: frozenset[str] = frozenset(("127.0.0.1", "localhost"))


def _loopback_host_port(gateway_url: str) -> tuple[str, int] | None:
    address = split_user_address(gateway_url)
    if address is None or not is_loopback_host(address.host):
        return None
    if address.port is not None:
        return address.host.rstrip("."), address.port
    return address.host.rstrip("."), 443 if address.scheme == "https" else 80


def agy_gateway_bypass_warning(
    program: str, calling_env: Mapping[str, str], proxy_port: int, local_llm_base: str | None
) -> str | None:
    if local_llm_base or os.path.basename(program) not in AGY_GATEWAY_PROGRAMS:
        return None
    gateway_url = calling_env.get(AGY_LLM_GATEWAY_URL_VARIABLE, "").strip()
    host_port = _loopback_host_port(gateway_url) if gateway_url else None
    if host_port is None or (host_port[0] in PROXY_HOSTS and host_port[1] == proxy_port):
        return None
    return (
        f"⚠️  {AGY_LLM_GATEWAY_URL_VARIABLE} {displayable_address(gateway_url)} is a loopback address, so agy sends "
        f"model requests to it directly and they bypass the holon-coherence proxy on port {proxy_port}. "
        f"Unset {AGY_LLM_GATEWAY_URL_VARIABLE}, or declare the server with "
        "--local-llm-base <host:port> --model <id> so requests go through the proxy."
    )


def workload_bypass_warning(
    command: str, calling_env: Mapping[str, str], proxy_port: int, local_llm_base: str | None
) -> str | None:
    program = named_program(command, AGY_GATEWAY_PROGRAMS)
    if program is None and text_without_comments(command) is not None:
        return None
    return agy_gateway_bypass_warning(program or "agy", calling_env, proxy_port, local_llm_base)
