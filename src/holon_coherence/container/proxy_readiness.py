from __future__ import annotations

import enum
import http.client
import time
import urllib.error
import urllib.request
from typing import Any

from holon_coherence.container.docker_probe import is_container_running

_READINESS_PATHS = ("/holon/api/metrics", "/_holon/metrics")
_READINESS_NETWORK_ERRORS = (
    urllib.error.URLError,
    ConnectionRefusedError,
    OSError,
    TimeoutError,
    http.client.RemoteDisconnected,
    http.client.HTTPException,
)


class _Probe(enum.Enum):
    READY = "ready"
    NEXT_ENDPOINT = "next-endpoint"
    RETRY = "retry"


def _urlopen_no_proxy(req: urllib.request.Request, timeout: float) -> Any:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=timeout)


def _probe_readiness_url(url: str) -> _Probe:
    req = urllib.request.Request(url, headers={"User-Agent": "holon-coherence-readiness"})
    try:
        resp = _urlopen_no_proxy(req, timeout=1.0)
        try:
            status = getattr(resp, "status", None) or getattr(resp, "code", None)
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
    except urllib.error.HTTPError as exc:
        return _Probe.NEXT_ENDPOINT if exc.code == 404 else _Probe.RETRY
    except _READINESS_NETWORK_ERRORS:
        return _Probe.RETRY
    return _Probe.READY if status == 200 else _Probe.NEXT_ENDPOINT


def _probe_proxy_endpoints(port: int) -> bool:
    for path in _READINESS_PATHS:
        outcome = _probe_readiness_url(f"http://127.0.0.1:{port}{path}")
        if outcome is _Probe.READY:
            return True
        if outcome is _Probe.RETRY:
            return False
    return False


def poll_until_ready(port: int, container_name: str, timeout: float, poll_interval: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_container_running(container_name):
            return False
        if _probe_proxy_endpoints(port):
            return True
        time.sleep(poll_interval)
    return False
