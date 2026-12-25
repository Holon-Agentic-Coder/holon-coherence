from __future__ import annotations

import socket
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from holon_coherence.commands.agy_version_probe import (
    OLDEST_PROVEN_AGY_VERSION_TEXT,
    AgyProbeContext,
    agy_fail_closed_env,
    agy_version_refusal,
)
from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.host_local import LocalTarget

AGY_GATEWAY_PLACEHOLDER_KEY = "holon-local-gateway-placeholder"
AGY_GATEWAY_WIRE_PROTOCOL = "openai"
AGY_PROMPT_OPTIONS: frozenset[str] = frozenset({"p", "print", "prompt", "i", "prompt-interactive"})
AGY_MODEL_OPTION = "model"
AGY_VALUE_OPTIONS: frozenset[str] = AGY_PROMPT_OPTIONS | {AGY_MODEL_OPTION}
AGY_NO_SERVER_OPTION = "no-server"
AGY_NO_SERVER_VALUES: tuple[str | None, ...] = (None, "true")
AGY_LAUNCH_FORMS = (
    "only an interactive session or a prompt run starts: -p, --print, --prompt, -i or --prompt-interactive with its "
    "text, plus --model <declared id> and --no-server, each with one or two dashes"
)
HOST_REACHABILITY_TIMEOUT_SECONDS = 3.0
MISSING_MODEL_REASON = "no local model id is declared (pass --model <id>)"

Connector = Callable[..., Any]


@dataclass(frozen=True)
class AgyGatewayRoute:
    port: int
    model: str
    server_path: str = ""

    def child_env(self, base_env: Mapping[str, str], closed_port: int) -> dict[str, str]:
        return {
            **agy_fail_closed_env(base_env, closed_port),
            "AGY_LLM_GATEWAY_URL": f"http://127.0.0.1:{self.port}{self.server_path}",
            "AGY_LLM_GATEWAY_API_KEY": AGY_GATEWAY_PLACEHOLDER_KEY,
            "AGY_LLM_GATEWAY_WIRE_PROTOCOL": AGY_GATEWAY_WIRE_PROTOCOL,
            "AGY_LLM_GATEWAY_MODELS": self.model,
        }

    def launch_command(self, binary_path: str, agent_args: Sequence[str]) -> list[str]:
        # why: --no-server keeps a shared agy server started without the gateway settings from serving this run
        forwarded_args = [
            token
            for name, _value, group in _option_groups(_without_leading_separator(agent_args))
            if name not in (AGY_MODEL_OPTION, AGY_NO_SERVER_OPTION)
            for token in group
        ]
        return [binary_path, "--model", self.model, f"--{AGY_NO_SERVER_OPTION}", *forwarded_args]


def _without_leading_separator(agent_args: Sequence[str]) -> list[str]:
    args = list(agent_args)
    return args[1:] if args[:1] == ["--"] else args


def _canonical_option(arg: str) -> tuple[str | None, str | None]:
    if arg.startswith("--"):
        body = arg[2:]
    elif arg.startswith("-") and len(arg) > 1:
        body = arg[1:]
    else:
        return None, None
    name, separator, value = body.partition("=")
    return name, value if separator else None


def _option_groups(args: Sequence[str]) -> Iterator[tuple[str | None, str | None, list[str]]]:
    index = 0
    while index < len(args):
        name, inline_value = _canonical_option(args[index])
        takes_next_argument = name in AGY_VALUE_OPTIONS and inline_value is None
        group = list(args[index : index + (2 if takes_next_argument else 1)])
        yield name, group[1] if takes_next_argument and len(group) == 2 else inline_value, group
        index += len(group)


def agy_argument_refusal(agent_args: Sequence[str], model: str) -> str | None:
    for name, value, group in _option_groups(_without_leading_separator(agent_args)):
        if name == AGY_NO_SERVER_OPTION and value in AGY_NO_SERVER_VALUES:
            continue
        if name not in AGY_VALUE_OPTIONS:
            return f"the argument '{group[0]}' is not accepted for agy; {AGY_LAUNCH_FORMS}"
        if not value:
            return f"the arguments for agy give {group[0]} no value; {AGY_LAUNCH_FORMS}"
        if name == AGY_MODEL_OPTION and value != model:
            return f"the arguments for agy name the model '{value}' instead of the declared '{model}'"
    return None


def endpoint_reachable_from_host(target: LocalTarget, connect: Connector = socket.create_connection) -> bool:
    if target.port is None:
        return False
    try:
        connection = connect((target.host, target.port), timeout=HOST_REACHABILITY_TIMEOUT_SECONDS)
    except OSError:
        return False
    connection.close()
    return True


def _endpoint_refusal(route: LocalLlmRoute | None, port: int) -> str | None:
    if route is None:
        return "the local endpoint is not usable"
    if route.target.port is None:
        return f"the local endpoint {route.target.canonical} names no port, so it cannot be verified"
    if route.target.port == port:
        return f"the local endpoint port {route.target.port} is the proxy port"
    return None


def agy_gateway_refusal_message(reason: str) -> str:
    return (
        f"Error: agy cannot be routed to the local model server: {reason}.\n"
        "Nothing was started and nothing was sent.\nThere is no verified way to make 'agy' use a local endpoint "
        f"except its model gateway, which needs --model <id>, agy {OLDEST_PROVEN_AGY_VERSION_TEXT} or newer and an "
        "endpoint with a port that the host can reach.\nTo use the cloud deliberately, run it again without "
        '--local-llm-base, --local-llm-endpoint and HOLON_LOCAL_LLM_BASE, e.g. holon-coherence agy -p "..."'
    )


def plan_agy_gateway_route(
    *,
    agent_args: Sequence[str],
    model: str | None,
    port: int,
    route: LocalLlmRoute | None,
    probe: AgyProbeContext,
) -> AgyGatewayRoute | str:
    if not model:
        return agy_gateway_refusal_message(MISSING_MODEL_REASON)
    argument_refusal = agy_argument_refusal(agent_args, model)
    if argument_refusal:
        return agy_gateway_refusal_message(argument_refusal)
    endpoint_refusal = _endpoint_refusal(route, port)
    if endpoint_refusal is not None or route is None:
        return agy_gateway_refusal_message(endpoint_refusal or "the local endpoint is not usable")
    if not endpoint_reachable_from_host(route.target):
        return agy_gateway_refusal_message(f"the local endpoint {route.target.canonical} is not reachable")
    version_refusal = agy_version_refusal(probe.binary_path, probe.base_env, probe.closed_port)
    if version_refusal:
        return agy_gateway_refusal_message(version_refusal)
    return AgyGatewayRoute(port=port, model=model, server_path=route.server_path)
