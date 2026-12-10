from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from holon_coherence.container.docker_probe import get_container_name
from holon_coherence.container.lifecycle import ProxyLifecycle


def handle_stop(
    args: Any = None,
    *,
    stopper_fn: Callable[[str | None], object] | None = None,
) -> int:
    stopper = stopper_fn or ProxyLifecycle().stop
    target_container = getattr(args, "name", None) or get_container_name()
    stopper(target_container)
    return 0


def handle(args: Any) -> int:
    return handle_stop(args)


def register(subparsers: Any) -> argparse.ArgumentParser:
    stop_parser: argparse.ArgumentParser = subparsers.add_parser(
        "stop", help="Stop and remove running holon-coherence Docker container"
    )
    stop_parser.add_argument(
        "--name",
        default=None,
        help="Container name (defaults to HOLON_CONTAINER_NAME or holon-coherence-proxy)",
    )
    stop_parser.set_defaults(handler=handle)
    return stop_parser
