from __future__ import annotations

import argparse
import sys

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands import ab_test, agents, ca, docker_ops, metrics, runner, start, stop, web_token
from holon_coherence.commands.agent_flags import RunnerFlags, extract_runner_flags
from holon_coherence.commands.agent_help import _print_agent_help, _print_run_agent_help
from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS
from holon_coherence.commands.agents import AgentRunOptions, run_agent
from holon_coherence.commands.local_llm_route import _CONTAINER_GATEWAY_PROBE
from holon_coherence.container.lifecycle import is_in_container

COMMAND_MODULES = (
    start,
    stop,
    docker_ops,
    ca,
    web_token,
    metrics,
    ab_test,
    runner,
    agents,
)

# why: open work still imports these two from cli; they go once it imports from the owners.
__all__ = ["COMMAND_MODULES", "_CONTAINER_GATEWAY_PROBE", "build_parser", "is_in_container", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="holon-coherence",
        description="High-coherence, low-entropy optimization gateway for fractal coding agents.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    for cmd_mod in COMMAND_MODULES:
        cmd_mod.register(subparsers)
    return parser


def _runner_kwargs(flags: RunnerFlags) -> AgentRunOptions:
    kwargs = AgentRunOptions(ephemeral=flags.ephemeral, port=flags.port, local_llm_base=flags.local_llm_base)
    if flags.model is not None:
        kwargs["model"] = flags.model
    return kwargs


def _dispatch_run_agent(argv: list[str]) -> int:
    if not argv[1:]:
        _print_run_agent_help()
        return 1
    flags = extract_runner_flags(argv[1:])
    if flags.help_requested:
        if flags.agent_args and flags.agent_args[0] in SUPPORTED_AGENTS:
            _print_agent_help(flags.agent_args[0])
        else:
            _print_run_agent_help()
        return 0
    if not flags.agent_args:
        _print_run_agent_help()
        return 1
    agent_target = flags.agent_args[0]
    if agent_target not in SUPPORTED_AGENTS:
        supported_list = ", ".join(sorted(set(SUPPORTED_AGENTS)))
        print(
            f"Error: Unsupported agent '{agent_target}'. Supported agents: {supported_list}.",
            file=sys.stderr,
        )
        return 1
    return run_agent(agent_target, flags.agent_args[1:], **_runner_kwargs(flags))


def _dispatch_agent_argv(argv: list[str]) -> int | None:
    first = argv[0]
    if first in SUPPORTED_AGENTS:
        flags = extract_runner_flags(argv[1:])
        if flags.help_requested:
            _print_agent_help(first)
            return 0
        return run_agent(first, flags.agent_args, **_runner_kwargs(flags))
    if first == "run-agent":
        return _dispatch_run_agent(argv)
    return None


def _propagated_code(args: argparse.Namespace, result: object) -> int | None:
    if getattr(args, "propagates_exit", False):
        return result if isinstance(result, int) else 0
    return None


def _run(argv: list[str]) -> int | None:
    if argv and (code := _dispatch_agent_argv(argv)) is not None:
        return code
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if argv and args.command is not None and handler is not None:
        return _propagated_code(args, handler(args))
    parser.print_help(sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> None:
    try:
        code = _run(sys.argv[1:] if argv is None else argv)
    except CommandExit as exc:
        if exc.message is not None:
            print(exc.message, file=sys.stderr)
        code = exc.exit_code
    if code is not None:
        sys.exit(code)


if __name__ == "__main__":
    main()
