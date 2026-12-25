from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

from holon_coherence.payload_cleaner import CleaningResult
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.wire_log import is_flow_passive

__all__ = [
    "ErrorPolicy",
    "Outcome",
    "ProxyAddon",
    "RequestContext",
    "RequestInterceptor",
    "ResponseContext",
    "StepSpec",
    "hit_rate",
    "logger",
    "run_guarded",
    "run_steps",
]

ADDON_LOGGER_NAME = "holon_coherence.proxy.addon"
logger = logging.getLogger(ADDON_LOGGER_NAME)


class Outcome(Enum):
    CONTINUE = "continue"
    HALT = "halt"


class RequestInterceptor(Protocol):
    def detect_provider(self, url_or_path: str, payload: dict[str, Any] | None = None) -> str: ...

    def intercept_request_with_stats(
        self, endpoint: str, request_json: dict[str, Any], server_scope: str = ""
    ) -> tuple[dict[str, Any], dict[str, Any] | None, CleaningResult | None]: ...

    def intercept_request(
        self, endpoint: str, request_json: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]: ...

    def intercept_response(
        self,
        endpoint: str,
        request_json: dict[str, Any],
        response_json: dict[str, Any],
        status_code: int = 200,
        server_scope: str = "",
    ) -> None: ...


class ProxyAddon(Protocol):
    metrics: CumulativeMetrics
    wire_log_dir: str
    total_requests: int
    cache_hits: int
    default_passive: bool
    _base_wire_log_dir: str | None

    @property
    def interceptor(self) -> RequestInterceptor: ...

    def _proxy_own_ports(self) -> tuple[int, ...]: ...

    def _dump_flow_transaction(self, flow: Any, resp_data: Any, status_code: int = 200, **fields: Any) -> None: ...


class _StepContext(Protocol):
    @property
    def url(self) -> str: ...

    @property
    def passive(self) -> bool: ...


def hit_rate(addon: ProxyAddon) -> float:
    return addon.cache_hits / addon.total_requests if addon.total_requests > 0 else 0.0


@dataclass
class _FlowContext:
    addon: ProxyAddon
    flow: Any
    url: str
    _passive: bool | None = field(default=None, init=False, repr=False)

    @property
    def passive(self) -> bool:
        if self._passive is None:
            self._passive = is_flow_passive(self.flow, default_passive=self.addon.default_passive)
        return self._passive


@dataclass
class RequestContext(_FlowContext):
    path_clean: str = ""
    method: str = "GET"
    data: Any = None
    provider: str = "unknown"
    is_local: bool = False
    cached_resp: Any = None
    clean_res: Any = None
    server_scope: str = ""

    @classmethod
    def from_flow(cls, addon: ProxyAddon, flow: Any) -> RequestContext:
        url = getattr(flow.request, "pretty_url", "")
        raw_path = getattr(flow.request, "path", "") or urlparse(url if "://" in url else f"http://{url}").path
        path_clean = raw_path.split("?")[0].rstrip("/")
        method = (getattr(flow.request, "method", "") or "GET").upper()
        return cls(addon=addon, flow=flow, url=url, path_clean=path_clean, method=method)


@dataclass
class ResponseContext(_FlowContext):
    status_code: int = 200
    provider: str = "unknown"
    req_data: Any = None
    resp_data: Any = None
    is_sse: bool = False
    elapsed_ms: float = 0.0
    telemetry: Any = None
    server_scope: str = ""

    @classmethod
    def from_flow(cls, addon: ProxyAddon, flow: Any) -> ResponseContext | None:
        if getattr(flow, "request", None) is None or getattr(flow, "response", None) is None:
            return None
        url = getattr(flow.request, "pretty_url", "")
        status_code = getattr(flow.response, "status_code", 200)
        provider = getattr(flow, "provider", "unknown")
        if provider == "unknown" or getattr(flow, "is_cached", False):
            return None
        server_scope = getattr(flow, "holon_server_scope", "")
        return cls(
            addon=addon, flow=flow, url=url, status_code=status_code, provider=provider, server_scope=server_scope
        )


StepMode = Literal["always", "active", "passive"]


@dataclass(frozen=True)
class StepSpec[ContextT: _StepContext]:
    name: str
    fn: Callable[[ContextT], Outcome]
    mode: StepMode = "always"


@dataclass(frozen=True)
class ErrorPolicy:
    json_message: str | None
    exception_message: str
    exception_level: Literal["exception", "debug"]
    exception_arg: Literal["url", "exc"] = "url"


def run_steps[ContextT: _StepContext](steps: Iterable[StepSpec[ContextT]], ctx: ContextT) -> Outcome:
    for step in steps:
        if step.mode != "always" and ctx.passive != (step.mode == "passive"):
            continue
        if step.fn(ctx) is Outcome.HALT:
            return Outcome.HALT
    return Outcome.CONTINUE


def _log_failure(policy: ErrorPolicy, ctx: _StepContext, exc: Exception) -> None:
    arg = ctx.url if policy.exception_arg == "url" else exc
    if policy.exception_level == "exception":
        logger.exception(policy.exception_message, arg)
    else:
        logger.debug(policy.exception_message, arg)


def run_guarded[ContextT: _StepContext](
    steps: Iterable[StepSpec[ContextT]], ctx: ContextT, policy: ErrorPolicy
) -> None:
    try:
        run_steps(steps, ctx)
    except json.JSONDecodeError as exc:
        if policy.json_message is None:
            _log_failure(policy, ctx, exc)
        else:
            logger.debug(policy.json_message, ctx.url, exc)
    except Exception as exc:  # why: one failing step must not crash the proxy
        _log_failure(policy, ctx, exc)
