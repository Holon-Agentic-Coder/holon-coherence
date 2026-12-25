from __future__ import annotations

import enum
import http.client
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from holon_coherence.container.docker_probe import is_container_running
from holon_coherence.proxy_capability import CAPABILITY_PATH

CAPABILITY_PROBE_TIMEOUT_SECONDS = 2.0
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


def _read_capability(port: int) -> bytes:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{CAPABILITY_PATH}", headers={"User-Agent": "holon-coherence-capability"}
    )
    with _urlopen_no_proxy(req, timeout=CAPABILITY_PROBE_TIMEOUT_SECONDS) as resp:
        return bytes(resp.read())


def fetch_capability(port: int, read_fn: Callable[[int], bytes] = _read_capability) -> object | None:
    try:
        return json.loads(read_fn(port).decode("utf-8"))
    except (*_READINESS_NETWORK_ERRORS, json.JSONDecodeError, UnicodeDecodeError):
        return None
