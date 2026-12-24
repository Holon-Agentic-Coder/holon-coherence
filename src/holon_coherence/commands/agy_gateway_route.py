from __future__ import annotations

import json
import os
import re
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from holon_coherence.commands.local_llm_route import LocalLlmRoute
from holon_coherence.host_local import LocalTarget

OLDEST_PROVEN_AGY_VERSION: tuple[int, int, int] = (1, 6, 4)
OLDEST_PROVEN_AGY_VERSION_TEXT = ".".join(map(str, OLDEST_PROVEN_AGY_VERSION))
AGY_GATEWAY_PLACEHOLDER_KEY = "holon-local-gateway-placeholder"
AGY_GATEWAY_WIRE_PROTOCOL = "openai"
AGY_AUTO_UPDATE_SWITCH = ("AGY_DISABLE_AUTO_UPDATE", "1")
AGY_MODEL_FLAGS: frozenset[str] = frozenset({"--model", "-m"})
AGY_REFUSED_FLAG_WORDS: tuple[str, ...] = ("settings", "config", "server")
AGY_KEPT_SERVER_FLAG = "--no-server"
HOST_REACHABILITY_TIMEOUT_SECONDS = 3.0
MISSING_MODEL_REASON = "no local model id is declared (pass --model <id>)"

_VERSION_PATTERN = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_CHANGELOG_HEADING = re.compile(r"^#+\s*\[?v?(\d+\.\d+\.\d+)\]?(?:\s|$)")

Connector = Callable[..., Any]


@dataclass(frozen=True)
class AgyGatewayRoute:
    port: int
    model: str

    def env_overrides(self) -> dict[str, str]:
        auto_update_var, auto_update_disabled = AGY_AUTO_UPDATE_SWITCH
        return {
            "AGY_LLM_GATEWAY_URL": f"http://127.0.0.1:{self.port}",
            "AGY_LLM_GATEWAY_API_KEY": AGY_GATEWAY_PLACEHOLDER_KEY,
            "AGY_LLM_GATEWAY_WIRE_PROTOCOL": AGY_GATEWAY_WIRE_PROTOCOL,
            "AGY_LLM_GATEWAY_MODELS": self.model,
            auto_update_var: auto_update_disabled,
        }

    def launch_command(self, binary_path: str, agent_args: Sequence[str]) -> list[str]:
        # why: --no-server keeps a shared agy server started without the gateway settings from serving this run
        forwarded_args = _without_declared_model(_without_leading_separator(agent_args), self.model)
        return [binary_path, "--model", self.model, AGY_KEPT_SERVER_FLAG, *forwarded_args]


def _without_leading_separator(agent_args: Sequence[str]) -> list[str]:
    args = list(agent_args)
    return args[1:] if args[:1] == ["--"] else args


def _without_declared_model(args: list[str], model: str) -> list[str]:
    kept: list[str] = []
    index = 0
    while index < len(args):
        flag, inline_value = _flag_and_inline_value(args[index])
        separate_value = inline_value is None and args[index + 1 : index + 2] == [model]
        if flag in AGY_MODEL_FLAGS and (inline_value == model or separate_value):
            index += 2 if separate_value else 1
            continue
        kept.append(args[index])
        index += 1
    return kept


def parse_agy_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_PATTERN.fullmatch(text.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def _version_from_package_json(path: Path) -> tuple[int, int, int] | None:
    try:
        version = json.loads(path.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return parse_agy_version(version) if isinstance(version, str) else None


def _version_from_changelog(path: Path) -> tuple[int, int, int] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    for line in lines:
        heading = _CHANGELOG_HEADING.match(line)
        if heading:
            return parse_agy_version(heading.group(1))
    return None


def installed_agy_version(binary_path: str) -> tuple[int, int, int] | None:
    # why: agy is never run to learn its version; only package.json or the bundled changelog beside it is read
    try:
        install_dir = Path(os.path.realpath(binary_path)).parent
    except (OSError, ValueError):
        return None
    readers = (("package.json", _version_from_package_json), ("CHANGELOG.md", _version_from_changelog))
    for directory in (install_dir, install_dir.parent):
        for file_name, read_version in readers:
            if (directory / file_name).is_file():
                return read_version(directory / file_name)
    return None


def _flag_and_inline_value(arg: str) -> tuple[str, str | None]:
    flag, separator, value = arg.partition("=")
    return flag, value if separator else None


def agy_argument_conflict(agent_args: Sequence[str], model: str) -> str | None:
    args = _without_leading_separator(agent_args)
    for index, arg in enumerate(args):
        if not arg.startswith("-") or arg in ("-", "--", AGY_KEPT_SERVER_FLAG):
            continue
        flag, inline_value = _flag_and_inline_value(arg)
        if flag in AGY_MODEL_FLAGS:
            named_model = inline_value if inline_value is not None else next(iter(args[index + 1 :]), None)
            if named_model is None:
                return f"the arguments for agy end with {flag} but give it no model value"
            if named_model != model:
                return f"the arguments for agy name the model '{named_model}' instead of the declared '{model}'"
            continue
        refused_word = next((word for word in AGY_REFUSED_FLAG_WORDS if word in flag.lower()), None)
        if refused_word == "server":
            return f"the arguments for agy select a shared server ({flag})"
        if refused_word:
            return f"the arguments for agy name a settings file ({flag})"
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


def _version_refusal(binary_path: str) -> str | None:
    version = installed_agy_version(binary_path)
    oldest = OLDEST_PROVEN_AGY_VERSION_TEXT
    if version is None:
        return f"no readable version was found for {binary_path}; agy {oldest} or newer is required"
    if version < OLDEST_PROVEN_AGY_VERSION:
        return f"agy {'.'.join(map(str, version))} is older than {oldest}, the oldest version proven to use the gateway"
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
    binary_path: str,
    agent_args: Sequence[str],
    model: str | None,
    port: int,
    route: LocalLlmRoute | None,
) -> AgyGatewayRoute | str:
    if not model:
        return agy_gateway_refusal_message(MISSING_MODEL_REASON)
    argument_conflict = agy_argument_conflict(agent_args, model)
    if argument_conflict:
        return agy_gateway_refusal_message(argument_conflict)
    endpoint_refusal = _endpoint_refusal(route, port)
    if endpoint_refusal is not None or route is None:
        return agy_gateway_refusal_message(endpoint_refusal or "the local endpoint is not usable")
    if not endpoint_reachable_from_host(route.target):
        return agy_gateway_refusal_message(f"the local endpoint {route.target.canonical} is not reachable")
    version_refusal = _version_refusal(binary_path)
    if version_refusal:
        return agy_gateway_refusal_message(version_refusal)
    return AgyGatewayRoute(port=port, model=model)
