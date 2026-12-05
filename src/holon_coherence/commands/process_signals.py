from __future__ import annotations

import contextlib
import signal
from collections.abc import Callable
from typing import Any

__all__ = ["forwarded_signals", "install_handlers", "real_fd", "restore_handlers"]


def real_fd(stream: Any, default: int) -> Any:
    try:
        return stream if (stream and stream.fileno() >= 0) else default
    except (AttributeError, OSError, ValueError):
        return default


def forwarded_signals(stdin: Any) -> tuple[list[int], dict[int, Any]]:
    old_handlers: dict[int, Any] = {}
    signals: list[int] = [signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        signals.append(signal.SIGHUP)
    if hasattr(signal, "SIGWINCH"):
        signals.append(signal.SIGWINCH)
    if stdin and stdin.isatty():
        with contextlib.suppress(ValueError, OSError):
            old_handlers[signal.SIGINT] = signal.signal(signal.SIGINT, signal.SIG_IGN)
    else:
        signals.append(signal.SIGINT)
    return signals, old_handlers


def install_handlers(signals: list[int], handler: Callable[[int, Any], None], old_handlers: dict[int, Any]) -> None:
    for sig in signals:
        with contextlib.suppress(ValueError, OSError):
            old_handlers[sig] = signal.signal(sig, handler)


def restore_handlers(old_handlers: dict[int, Any]) -> None:
    for saved_sig, handler in old_handlers.items():
        with contextlib.suppress(ValueError, OSError):
            signal.signal(saved_sig, handler)
