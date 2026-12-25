from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from typing import NoReturn

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands import ab_test, agents, ca, docker_ops, metrics, runner, start, stop, web_token
from holon_coherence.commands.address_display import WITHHELD_VALUE, refuse_endpoint_flags, shown_word
from holon_coherence.commands.agent_flags import RunnerFlags, extract_runner_flags
from holon_coherence.commands.agent_help import _print_agent_help, _print_run_agent_help
from holon_coherence.commands.agent_profiles import SUPPORTED_AGENTS
from holon_coherence.commands.agents import AgentRunOptions, run_agent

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

__all__ = ["COMMAND_MODULES", "build_parser", "main"]


def _withheld_arguments_error(prog: str, shown: Sequence[str]) -> str:
    return (
        f"Error: '{prog}' cannot read these arguments: {' '.join(shown)}\n"
        f"Each {WITHHELD_VALUE} stands for a word that is not repeated because it may carry a secret.\n"
        f"Run '{prog} --help' for the accepted options."
    )


def build_parser(words: Sequence[str] = ()) -> argparse.ArgumentParser:
    shown = [shown_word(word) for word in words]

    class Parser(argparse.ArgumentParser):
        # why: argparse repeats the words of the command line in its errors, and a word may carry a secret.
        def error(self, message: str) -> NoReturn:
            if shown == list(words):
                super().error(message)
            raise CommandExit(2, _withheld_arguments_error(self.prog, shown))

    parser = Parser(
        prog="holon-coherence",
        description="High-coherence, low-entropy optimization gateway for fractal coding agents.",
    )
    refuse_endpoint_flags(parser)
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    for cmd_mod in COMMAND_MODULES:
        cmd_mod.register(subparsers)
    return parser


def _runner_kwargs(flags: RunnerFlags) -> AgentRunOptions:
    kwargs = AgentRunOptions(ephemeral=flags.ephemeral, port=flags.port, local_llm_base=flags.local_llm_base)
    if flags.model is not None:
        kwargs["model"] = flags.model
    return kwargs


def _runner_flag_error(words: list[str]) -> str | None:
    try:
        extract_runner_flags(words)
    except CommandExit as exc:
        return exc.message
    return None


def _agent_runner_flags(argv: list[str]) -> RunnerFlags:
    try:
        return extract_runner_flags(argv[1:])
    except CommandExit as exc:
        shown = [shown_word(word) for word in argv]
        # why: the flag parser repeats a value in its error; an error that the shown words raise too repeats no secret.
        if exc.message is not None and exc.message == _runner_flag_error(shown[1:]):
            raise
        raise CommandExit(exc.exit_code, _withheld_arguments_error(f"holon-coherence {argv[0]}", shown)) from None


def _dispatch_run_agent(argv: list[str]) -> int:
    if not argv[1:]:
        _print_run_agent_help()
        return 1
    flags = _agent_runner_flags(argv)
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
            f"Error: Unsupported agent '{shown_word(agent_target)}'. Supported agents: {supported_list}.",
            file=sys.stderr,
        )
        return 1
    return run_agent(agent_target, flags.agent_args[1:], **_runner_kwargs(flags))


def _dispatch_agent_argv(argv: list[str]) -> int | None:
    first = argv[0]
    if first in SUPPORTED_AGENTS:
        flags = _agent_runner_flags(argv)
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


def _without_leading_separators(argv: list[str]) -> list[str]:
    start = 0
    while start < len(argv) and argv[start] == "--":
        start += 1
    return argv[start:]


def _run(argv: list[str]) -> int | None:
    argv = _without_leading_separators(argv)
    if argv and (code := _dispatch_agent_argv(argv)) is not None:
        return code
    parser = build_parser(argv)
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
