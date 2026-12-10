from __future__ import annotations

import email.message
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any, NoReturn, cast

import pytest

from holon_coherence.commands.start import (
    wait_for_proxy_ready,
)
from tests.recorder import Recorder


class _Raising:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: object, **kwargs: object) -> NoReturn:
        self.calls.append((args, kwargs))
        raise self.exc


class _FakeTime:
    def __init__(self, wall_step: float, sleep_step: float) -> None:
        self.wall = 1_000_000.0
        self.mono = 0.0
        self.wall_step = wall_step
        self.sleep_step = sleep_step
        self.time_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.sleep_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def time(self) -> float:
        self.time_calls.append(((), {}))
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def sleep(self, seconds: float) -> None:
        self.sleep_calls.append(((seconds,), {}))
        if len(self.sleep_calls) == 1:
            self.wall += self.wall_step
        self.wall += self.sleep_step
        self.mono += self.sleep_step


class _FakeOpener:
    def __init__(self, resp: object) -> None:
        self.open = Recorder.returning(resp)


class TestWaitForProxyReadySuite:
    def test_wait_for_proxy_ready_immediate_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_resp = SimpleNamespace(status=200)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(
            "holon_coherence.container.proxy_readiness._urlopen_no_proxy", Recorder.returning(mock_resp)
        )
        assert wait_for_proxy_ready(8080) is True

    def test_wait_for_proxy_ready_fail_fast_when_container_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        refused = urllib.error.URLError(ConnectionRefusedError())
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder(True, False))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", _Raising(refused))
        monkeypatch.setattr(time, "sleep", Recorder.returning(None))
        assert wait_for_proxy_ready(8080, timeout=15.0) is False


class TestWaitForProxyReady:
    def test_wait_for_proxy_ready_immediate_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_resp = SimpleNamespace(status=200)
        urlopen = Recorder.returning(mock_resp)
        sleep = Recorder()
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(time, "sleep", sleep)
        assert wait_for_proxy_ready(8080) is True
        assert len(urlopen.calls) == 1
        assert sleep.calls == []

    def test_wait_for_proxy_ready_retry_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_resp = SimpleNamespace(status=200)
        urlopen = Recorder(
            urllib.error.URLError(ConnectionRefusedError("Connection refused")),
            urllib.error.URLError(ConnectionRefusedError("Connection refused")),
            mock_resp,
        )
        sleep = Recorder.returning(None)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(time, "sleep", sleep)
        assert wait_for_proxy_ready(8080) is True
        assert len(urlopen.calls) == 3
        assert len(sleep.calls) == 2

    def test_wait_for_proxy_ready_fallback_endpoint_on_404(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_resp = SimpleNamespace(status=200)
        http_404 = urllib.error.HTTPError(
            url="http://127.0.0.1:8080/holon/api/metrics",
            code=404,
            msg="Not Found",
            hdrs=email.message.Message(),
            fp=None,
        )
        urlopen = Recorder(http_404, mock_resp)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(time, "sleep", Recorder.returning(None))
        assert wait_for_proxy_ready(8080) is True
        assert len(urlopen.calls) == 2
        first_url = urlopen.calls[0][0][0].full_url
        second_url = urlopen.calls[1][0][0].full_url
        assert first_url == "http://127.0.0.1:8080/holon/api/metrics"
        assert second_url == "http://127.0.0.1:8080/_holon/metrics"

    def test_wait_for_proxy_ready_fail_fast_when_container_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        refused = urllib.error.URLError(ConnectionRefusedError())
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder(True, False))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", _Raising(refused))
        monkeypatch.setattr(time, "sleep", Recorder.returning(None))
        assert wait_for_proxy_ready(8080, timeout=15.0) is False

    def test_wait_for_proxy_ready_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_time = _FakeTime(wall_step=0.0, sleep_step=1.0)
        urlopen = _Raising(urllib.error.URLError(ConnectionRefusedError()))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.time", fake_time)
        assert wait_for_proxy_ready(8080, timeout=3.0) is False
        assert len(urlopen.calls) == 3
        assert len(fake_time.sleep_calls) == 3

    def test_wait_for_proxy_ready_non_404_http_error_retries_without_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        http_503 = urllib.error.HTTPError(
            url="http://127.0.0.1:8080/holon/api/metrics",
            code=503,
            msg="Service Unavailable",
            hdrs=email.message.Message(),
            fp=None,
        )
        mock_resp = SimpleNamespace(status=200)
        urlopen = Recorder(http_503, mock_resp)
        sleep = Recorder.returning(None)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr(time, "sleep", sleep)
        assert wait_for_proxy_ready(8080) is True
        assert len(urlopen.calls) == 2
        assert urlopen.calls[1][0][0].full_url == "http://127.0.0.1:8080/holon/api/metrics"
        assert len(sleep.calls) == 1

    def test_wait_for_proxy_ready_ignores_env_proxy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_resp = SimpleNamespace(status=200)
        build = Recorder.returning(_FakeOpener(mock_resp))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr(urllib.request, "build_opener", build)
        monkeypatch.setattr(time, "sleep", Recorder.returning(None))
        assert wait_for_proxy_ready(8080) is True
        handler = build.calls[-1][0][0]
        assert isinstance(handler, urllib.request.ProxyHandler)
        assert cast(Any, handler).proxies == {}

    @staticmethod
    def _stepping_clock(wall_step: float) -> _FakeTime:
        return _FakeTime(wall_step=wall_step, sleep_step=0.25)

    def test_wait_for_proxy_ready_backwards_wall_step_does_not_extend(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_time = self._stepping_clock(-3600.0)
        urlopen = _Raising(urllib.error.URLError(ConnectionRefusedError()))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.time", fake_time)
        assert wait_for_proxy_ready(8080, timeout=1.0) is False
        assert len(urlopen.calls) == 4
        assert len(fake_time.time_calls) == 0

    def test_wait_for_proxy_ready_forwards_wall_step_does_not_short_circuit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_time = self._stepping_clock(+3600.0)
        urlopen = _Raising(urllib.error.URLError(ConnectionRefusedError()))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", urlopen)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.time", fake_time)
        assert wait_for_proxy_ready(8080, timeout=1.0) is False
        assert len(urlopen.calls) == 4
        assert len(fake_time.time_calls) == 0

    def test_wait_for_proxy_ready_returns_on_first_200_despite_wall_steps(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_time = self._stepping_clock(+3600.0)
        mock_resp = SimpleNamespace(status=200)
        refused = urllib.error.URLError(ConnectionRefusedError("Connection refused"))

        attempts: list[urllib.request.Request] = []

        def flaky_open(req: urllib.request.Request, timeout: float) -> Any:
            fake_time.wall -= 7200.0
            attempts.append(req)
            if len(attempts) <= 2:
                raise refused
            return mock_resp

        monkeypatch.setattr("holon_coherence.container.proxy_readiness.is_container_running", Recorder.returning(True))
        monkeypatch.setattr("holon_coherence.container.proxy_readiness._urlopen_no_proxy", flaky_open)
        monkeypatch.setattr("holon_coherence.container.proxy_readiness.time", fake_time)
        assert wait_for_proxy_ready(8080, timeout=15.0) is True
        assert len(attempts) == 3
        assert len(fake_time.sleep_calls) == 2
        assert len(fake_time.time_calls) == 0
