from __future__ import annotations

from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS as SUPPORTED_AGENTS
from holon_coherence.commands.agy_version_probe import OLDEST_PROVEN_AGY_VERSION_TEXT
from holon_coherence.commands.unverified_route import UNVERIFIED_LOCAL_ROUTE_PROFILES
from holon_coherence.host_local import GATEWAY_HOSTNAME
from holon_coherence.settings import DEFAULT_PROXY_PORT

_RUN_USAGE_TAIL = (
    "[--ephemeral] [--port PORT] "
    "[--model MODEL] [--local-llm-base BASE] [--local-llm-endpoint ENDPOINT] [--] [agent_args ...]\n"
)


def _print_agent_run_options() -> None:
    print("  agent_args            Arguments passed directly to the agent CLI\n")
    print("options:")
    print("  --ephemeral           Stop and remove the proxy container when the agent exits")
    print(f"  --port PORT           Proxy listen port (default: {DEFAULT_PROXY_PORT} or HOLON_PROXY_PORT)")
    print("  --model MODEL         Model identifier to configure for the agent")
    print(
        "  --local-llm-base BASE Host-local model server (e.g. localhost:8081) to intercept\n"
        f"                       and reroute via {GATEWAY_HOSTNAME} instead of bypassing the proxy"
    )
    print("  --local-llm-endpoint ENDPOINT Alias for --local-llm-base\n")
    print("note:")
    print("  Use '--' to pass flags directly to the underlying agent (e.g. '-- --help').")
    for profile in UNVERIFIED_LOCAL_ROUTE_PROFILES:
        print(
            f"  {profile.name} is refused when a local endpoint is declared (--local-llm-base, --local-llm-endpoint\n"
            "  or HOLON_LOCAL_LLM_BASE) unless its model gateway route applies. With an endpoint,\n"
            f"  {profile.name} starts only through its model gateway setting pointed at the proxy. It needs\n"
            "  --model and a reachable endpoint with a port. Only an interactive session or a prompt run\n"
            "  (-p, --print, --prompt, -i or --prompt-interactive with its text) starts; --model <id> and\n"
            "  --no-server are the only other accepted arguments. The version is read by running\n"
            f"  '{profile.name} --version' with no network route and must be {OLDEST_PROVEN_AGY_VERSION_TEXT}\n"
            "  or newer. If the proxy container cannot reach the endpoint, a proxy started without\n"
            "  --ephemeral keeps running.\n"
            "  'holon-coherence run' always refuses it."
        )


def _print_agent_help(agent_name: str) -> None:
    print(f"usage: holon-coherence {agent_name} " + _RUN_USAGE_TAIL)
    print(f"Run {agent_name} coding agent with automated background proxy and wire optimization.\n")
    print("positional arguments:")
    _print_agent_run_options()


def _print_run_agent_help() -> None:
    agents_str = ", ".join(SUPPORTED_AGENTS)
    print("usage: holon-coherence run-agent <agent> " + _RUN_USAGE_TAIL)
    print("Run a coding agent with automated background proxy and wire optimization.\n")
    print("positional arguments:")
    print(f"  agent                 Target agent ({agents_str})")
    _print_agent_run_options()
