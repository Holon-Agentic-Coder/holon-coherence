from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple, NoReturn

from holon_coherence.command_errors import CommandExit

MIN_TCP_PORT = 1
MAX_TCP_PORT = 65535


class RunnerFlags(NamedTuple):
    ephemeral: bool
    port: int | None
    agent_args: list[str]
    help_requested: bool = False
    local_llm_base: str | None = None
    model: str | None = None


@dataclass
class _RunnerFlagAccumulator:
    ephemeral: bool = False
    port: int | None = None
    help_requested: bool = False
    local_llm_base: str | None = None
    model: str | None = None
    agent_args: list[str] = field(default_factory=list)

    def to_flags(self) -> RunnerFlags:
        return RunnerFlags(
            self.ephemeral,
            self.port,
            self.agent_args,
            help_requested=self.help_requested,
            local_llm_base=self.local_llm_base,
            model=self.model,
        )


_LOCAL_LLM_FLAGS = ("--local-llm-base", "--local-llm-endpoint")


def _usage_error(message: str) -> NoReturn:
    raise CommandExit(1, message)


def _parse_flag_value(argv: list[str], idx: int, flag_name: str, error: str) -> tuple[str, int]:
    arg = argv[idx]
    if arg.startswith(f"{flag_name}="):
        value = arg.split("=", 1)[1]
        if not value:
            _usage_error(error)
        return value, idx + 1
    if idx + 1 >= len(argv) or argv[idx + 1] == "--":
        _usage_error(error)
    return argv[idx + 1], idx + 2


def _parse_port_flag(argv: list[str], idx: int) -> tuple[int, int]:
    raw, next_idx = _parse_flag_value(argv, idx, "--port", "Error: Option --port requires an argument.")
    try:
        port = int(raw)
    except ValueError:
        _usage_error(f"Error: Argument to --port must be an integer, got '{raw}'.")
    if not (MIN_TCP_PORT <= port <= MAX_TCP_PORT):
        _usage_error(f"Error: Port must be between {MIN_TCP_PORT} and {MAX_TCP_PORT}, got {port}.")
    return port, next_idx


def _consume_runner_arg(argv: list[str], idx: int, acc: _RunnerFlagAccumulator) -> int:
    arg = argv[idx]
    flag_name = arg.split("=", 1)[0]
    if arg == "--ephemeral":
        acc.ephemeral = True
        return idx + 1
    if arg in ("--help", "-h"):
        acc.help_requested = True
        return idx + 1
    if flag_name in _LOCAL_LLM_FLAGS:
        error = f"Error: Option {flag_name} requires an argument, e.g. localhost:8081."
        acc.local_llm_base, next_idx = _parse_flag_value(argv, idx, flag_name, error)
        return next_idx
    if flag_name == "--model":
        acc.model, next_idx = _parse_flag_value(argv, idx, flag_name, "Error: Option --model requires an argument.")
        forwarded_model_args = argv[idx:next_idx]
        acc.agent_args.extend(forwarded_model_args)
        return next_idx
    if flag_name == "--port":
        acc.port, next_idx = _parse_port_flag(argv, idx)
        return next_idx
    acc.agent_args.append(arg)
    return idx + 1


def extract_runner_flags(argv: list[str]) -> RunnerFlags:
    acc = _RunnerFlagAccumulator()
    idx = 0
    while idx < len(argv):
        if argv[idx] == "--":
            acc.agent_args.extend(argv[idx + 1 :])
            break
        idx = _consume_runner_arg(argv, idx, acc)
    return acc.to_flags()
