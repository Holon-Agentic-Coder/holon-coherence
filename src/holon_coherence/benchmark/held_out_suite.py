from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from holon_coherence.benchmark.held_out_defect_handlers import DEFECT_HANDLERS
from holon_coherence.benchmark.held_out_provider_handlers import PROVIDER_HANDLERS
from holon_coherence.benchmark.held_out_proxy_handlers import PROXY_HANDLERS
from holon_coherence.benchmark.held_out_tasks import HELD_OUT_TASKS
from holon_coherence.benchmark.pass_at_1 import BenchmarkTask, Clock, PassAtOneReport, run_pass_at_1

Handler = Callable[[], bool]

HANDLER_MAPS: tuple[Mapping[str, Handler], ...] = (PROXY_HANDLERS, PROVIDER_HANDLERS, DEFECT_HANDLERS)
TASK_ERRORS = (ValueError, TypeError, LookupError, AttributeError, KeyError)


def merge_handlers(maps: Iterable[Mapping[str, Handler]]) -> dict[str, Handler]:
    merged: dict[str, Handler] = {}
    for handler_map in maps:
        for task_id, handler in handler_map.items():
            if task_id in merged:
                raise ValueError(f"task {task_id!r} has more than one handler")
            merged[task_id] = handler
    return merged


def handler_for(task: BenchmarkTask, handlers: Mapping[str, Handler]) -> Handler:
    if task.task_id not in handlers:
        raise LookupError(f"task {task.task_id!r} has no handler")
    return handlers[task.task_id]


def build_suite(
    tasks: Iterable[BenchmarkTask] = HELD_OUT_TASKS,
    maps: Iterable[Mapping[str, Handler]] = HANDLER_MAPS,
) -> dict[str, Handler]:
    handlers = merge_handlers(maps)
    return {task.task_id: handler_for(task, handlers) for task in tasks}


def evaluate_task(task: BenchmarkTask, suite: Mapping[str, Handler]) -> bool:
    try:
        return bool(suite[task.task_id]())
    except TASK_ERRORS:  # why: one broken task scores False instead of aborting the whole audit run
        return False


def run_held_out_suite(
    commit_sha: str,
    clock: Clock,
    tasks: tuple[BenchmarkTask, ...] = HELD_OUT_TASKS,
    maps: Iterable[Mapping[str, Handler]] = HANDLER_MAPS,
) -> PassAtOneReport:
    suite = build_suite(tasks, maps)
    return run_pass_at_1(commit_sha, tasks, lambda task: evaluate_task(task, suite), clock)
