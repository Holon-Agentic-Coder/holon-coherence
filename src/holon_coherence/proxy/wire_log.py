from __future__ import annotations

import atexit
import concurrent.futures
import logging
import sys
import threading
from typing import Any

try:
    from mitmproxy import ctx
except ImportError:
    ctx = None  # type: ignore[assignment]

from holon_coherence.metrics_math import DEFAULT_WIRE_LOG_DIR
from holon_coherence.proxy.wire_log_store import persist_transaction
from holon_coherence.settings import DEFAULT_WIRE_LOG_MAX_PENDING, CoherenceSettings

__all__ = [
    "WIRE_LOG_DIR",
    "WIRE_LOG_MAX_PENDING",
    "_discard_pending_future",
    "_get_wire_log_executor",
    "_pending_wire_log_futures",
    "_wire_log_executor",
    "_wire_log_lock",
    "_write_transaction_sync",
    "dump_wire_transaction",
    "flush_wire_logs",
    "get_dropped_wire_log_count",
    "is_flow_passive",
    "is_passive_monitoring",
    "is_wire_logging_enabled",
    "log_telemetry",
    "shutdown_wire_logs",
]

logger = logging.getLogger(__name__)

WIRE_LOG_DIR = DEFAULT_WIRE_LOG_DIR
WIRE_LOG_MAX_PENDING = DEFAULT_WIRE_LOG_MAX_PENDING


def is_wire_logging_enabled() -> bool:
    return CoherenceSettings.from_env().enable_wire_logging


def is_passive_monitoring() -> bool:
    settings = CoherenceSettings.from_env()
    return settings.passive_monitoring or not settings.token_reduction


_PASSIVE_HEADER_KEYS = ("x-holon-passive", "x-holon-mode", "X-Holon-Passive", "X-Holon-Mode")
_PASSIVE_HEADER_VALUES = ("1", "true", "yes", "baseline", "passive")
_ACTIVE_HEADER_VALUES = ("0", "false", "no", "optimized", "active")


def _passive_header_vote(value: Any) -> bool | None:
    if not value:
        return None
    normalised = value.strip().lower()
    if normalised in _PASSIVE_HEADER_VALUES:
        return True
    if normalised in _ACTIVE_HEADER_VALUES:
        return False
    return None


def _first_passive_header_vote(headers: Any) -> bool | None:
    for key in _PASSIVE_HEADER_KEYS:
        vote = _passive_header_vote(headers.get(key))
        if vote is not None:
            return vote
    return None


def is_flow_passive(flow: Any, default_passive: bool | None = None) -> bool:
    vote = None
    try:
        headers = getattr(getattr(flow, "request", None), "headers", None)
        if headers is not None:
            vote = _first_passive_header_vote(headers)
    except (AttributeError, TypeError, ValueError) as exc:
        logger.debug("Failed to inspect passive flow headers: %s", exc)
    if vote is not None:
        return vote
    return default_passive if default_passive is not None else is_passive_monitoring()


_wire_log_executor: concurrent.futures.ThreadPoolExecutor | None = None
_pending_wire_log_futures: set[concurrent.futures.Future] = set()
_wire_log_lock = threading.RLock()
_dropped_wire_log_count = 0


def _completed_future() -> concurrent.futures.Future:
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(None)
    return future


def _wire_log_max_pending() -> int:
    return CoherenceSettings.from_env().wire_log_max_pending


def get_dropped_wire_log_count(reset: bool = False) -> int:
    global _dropped_wire_log_count
    with _wire_log_lock:
        count = _dropped_wire_log_count
        if reset:
            _dropped_wire_log_count = 0
        return count


def _get_wire_log_executor() -> concurrent.futures.ThreadPoolExecutor:
    global _wire_log_executor
    with _wire_log_lock:
        if _wire_log_executor is None or getattr(_wire_log_executor, "_shutdown", False):
            _wire_log_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="mitm_wire_logger"
            )
        return _wire_log_executor


def _write_transaction_sync(record: dict[str, Any], wire_log_dir: str) -> None:
    persist_transaction(record, wire_log_dir)


def dump_wire_transaction(record: dict[str, Any], wire_log_dir: str | None = None) -> concurrent.futures.Future:
    global _dropped_wire_log_count
    target_dir = wire_log_dir or CoherenceSettings.from_env().wire_log_dir_override or WIRE_LOG_DIR
    if not is_wire_logging_enabled() or not target_dir:
        return _completed_future()

    with _wire_log_lock:
        _pending_wire_log_futures.difference_update([f for f in _pending_wire_log_futures if f.done()])
        if len(_pending_wire_log_futures) >= _wire_log_max_pending():
            _dropped_wire_log_count += 1
            return _completed_future()
        future = _get_wire_log_executor().submit(_write_transaction_sync, record, target_dir)
        _pending_wire_log_futures.add(future)
    future.add_done_callback(_discard_pending_future)
    return future


def _discard_pending_future(future: concurrent.futures.Future) -> None:
    with _wire_log_lock:
        _pending_wire_log_futures.discard(future)


def flush_wire_logs(timeout: float = 5.0) -> None:
    with _wire_log_lock:
        pending = list(_pending_wire_log_futures)
    if pending:
        concurrent.futures.wait(pending, timeout=timeout)


def shutdown_wire_logs(wait: bool = True, timeout: float = 5.0) -> None:
    global _wire_log_executor
    flush_wire_logs(timeout=timeout)
    with _wire_log_lock:
        if _wire_log_executor is not None and not getattr(_wire_log_executor, "_shutdown", False):
            try:
                _wire_log_executor.shutdown(wait=wait)
            except RuntimeError as exc:  # why: a shutdown race must not block interpreter teardown
                logger.debug("Error shutting down wire log executor: %s", exc)
            _wire_log_executor = None


atexit.register(shutdown_wire_logs)


def log_telemetry(msg: str) -> None:
    active_ctx = ctx
    mod = sys.modules.get("holon_coherence.mitm_addon")
    if mod is not None and hasattr(mod, "ctx"):
        active_ctx = mod.ctx
    if active_ctx and hasattr(active_ctx, "log") and hasattr(active_ctx.log, "info"):
        try:
            active_ctx.log.info(msg)
            return
        except (AttributeError, RuntimeError, TypeError, OSError) as exc:
            logger.debug("mitmproxy ctx.log.info failed, falling back to stdlib logger: %s", exc)
    logger.info(msg)
