from __future__ import annotations

import email.message
import urllib.error
import urllib.request
from typing import Any, cast
from unittest.mock import MagicMock, patch

from holon_coherence.commands.start import (
    wait_for_proxy_ready,
)


class TestWaitForProxyReadySuite:
    def test_wait_for_proxy_ready_immediate_success(self) -> None:
        mock_resp = MagicMock(status=200)
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", return_value=mock_resp),
        ):
            assert wait_for_proxy_ready(8080) is True

    def test_wait_for_proxy_ready_fail_fast_when_container_exits(self) -> None:
        refused = urllib.error.URLError(ConnectionRefusedError())
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", side_effect=[True, False]),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=refused),
            patch("time.sleep"),
        ):
            assert wait_for_proxy_ready(8080, timeout=15.0) is False


class TestWaitForProxyReady:
    def test_wait_for_proxy_ready_immediate_success(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status = 200
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", return_value=mock_resp) as mock_urlopen,
            patch("time.sleep") as mock_sleep,
        ):
            assert wait_for_proxy_ready(8080) is True
            assert mock_urlopen.call_count == 1
            mock_sleep.assert_not_called()

    def test_wait_for_proxy_ready_retry_success(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status = 200
        side_effects = [
            urllib.error.URLError(ConnectionRefusedError("Connection refused")),
            urllib.error.URLError(ConnectionRefusedError("Connection refused")),
            mock_resp,
        ]
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=side_effects) as mock_urlopen,
            patch("time.sleep") as mock_sleep,
        ):
            assert wait_for_proxy_ready(8080) is True
            assert mock_urlopen.call_count == 3
            assert mock_sleep.call_count == 2

    def test_wait_for_proxy_ready_fallback_endpoint_on_404(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status = 200
        http_404 = urllib.error.HTTPError(
            url="http://127.0.0.1:8080/holon/api/metrics",
            code=404,
            msg="Not Found",
            hdrs=email.message.Message(),
            fp=None,
        )
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch(
                "holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=[http_404, mock_resp]
            ) as mock_urlopen,
            patch("time.sleep"),
        ):
            assert wait_for_proxy_ready(8080) is True
            assert mock_urlopen.call_count == 2
            first_url = mock_urlopen.call_args_list[0][0][0].full_url
            second_url = mock_urlopen.call_args_list[1][0][0].full_url
            assert first_url == "http://127.0.0.1:8080/holon/api/metrics"
            assert second_url == "http://127.0.0.1:8080/_holon/metrics"

    def test_wait_for_proxy_ready_fail_fast_when_container_exits(self) -> None:
        refused = urllib.error.URLError(ConnectionRefusedError())
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", side_effect=[True, False]),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=refused),
            patch("time.sleep"),
        ):
            assert wait_for_proxy_ready(8080, timeout=15.0) is False

    def test_wait_for_proxy_ready_timeout(self) -> None:
        clock = [0.0]
        fake_time = MagicMock()
        fake_time.monotonic.side_effect = lambda: clock[0]
        fake_time.sleep.side_effect = lambda s: clock.__setitem__(0, clock[0] + 1.0)
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch(
                "holon_coherence.container.lifecycle._urlopen_no_proxy",
                side_effect=urllib.error.URLError(ConnectionRefusedError()),
            ) as mock_urlopen,
            patch("holon_coherence.container.lifecycle.time", fake_time),
        ):
            assert wait_for_proxy_ready(8080, timeout=3.0) is False
            assert mock_urlopen.call_count == 3
            assert fake_time.sleep.call_count == 3

    def test_wait_for_proxy_ready_non_404_http_error_retries_without_fallback(self) -> None:
        http_503 = urllib.error.HTTPError(
            url="http://127.0.0.1:8080/holon/api/metrics",
            code=503,
            msg="Service Unavailable",
            hdrs=email.message.Message(),
            fp=None,
        )
        mock_resp = MagicMock()
        mock_resp.status = 200
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch(
                "holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=[http_503, mock_resp]
            ) as mock_urlopen,
            patch("time.sleep") as mock_sleep,
        ):
            assert wait_for_proxy_ready(8080) is True
            assert mock_urlopen.call_count == 2
            assert mock_urlopen.call_args_list[1][0][0].full_url == "http://127.0.0.1:8080/holon/api/metrics"
            assert mock_sleep.call_count == 1

    def test_wait_for_proxy_ready_ignores_env_proxy(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_resp
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("urllib.request.build_opener", return_value=mock_opener) as mock_build,
            patch("time.sleep"),
        ):
            assert wait_for_proxy_ready(8080) is True
        handler = mock_build.call_args[0][0]
        assert isinstance(handler, urllib.request.ProxyHandler)
        assert cast(Any, handler).proxies == {}

    @staticmethod
    def _stepping_clock(wall_step: float) -> tuple[MagicMock, list[float], list[float]]:
        wall = [1_000_000.0]
        mono = [0.0]
        fake_time = MagicMock()
        fake_time.time.side_effect = lambda: wall[0]
        fake_time.monotonic.side_effect = lambda: mono[0]

        def fake_sleep(_seconds: float) -> None:
            if fake_time.sleep.call_count == 1:
                wall[0] += wall_step
            wall[0] += 0.25
            mono[0] += 0.25

        fake_time.sleep.side_effect = fake_sleep
        return fake_time, wall, mono

    def test_wait_for_proxy_ready_backwards_wall_step_does_not_extend(self) -> None:
        fake_time, _wall, _mono = self._stepping_clock(-3600.0)
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch(
                "holon_coherence.container.lifecycle._urlopen_no_proxy",
                side_effect=urllib.error.URLError(ConnectionRefusedError()),
            ) as mock_urlopen,
            patch("holon_coherence.container.lifecycle.time", fake_time),
        ):
            assert wait_for_proxy_ready(8080, timeout=1.0) is False
        assert mock_urlopen.call_count == 4
        assert fake_time.time.call_count == 0

    def test_wait_for_proxy_ready_forwards_wall_step_does_not_short_circuit(self) -> None:
        fake_time, _wall, _mono = self._stepping_clock(+3600.0)
        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch(
                "holon_coherence.container.lifecycle._urlopen_no_proxy",
                side_effect=urllib.error.URLError(ConnectionRefusedError()),
            ) as mock_urlopen,
            patch("holon_coherence.container.lifecycle.time", fake_time),
        ):
            assert wait_for_proxy_ready(8080, timeout=1.0) is False
        assert mock_urlopen.call_count == 4
        assert fake_time.time.call_count == 0

    def test_wait_for_proxy_ready_returns_on_first_200_despite_wall_steps(self) -> None:
        fake_time, wall, _mono = self._stepping_clock(+3600.0)
        mock_resp = MagicMock()
        mock_resp.status = 200
        refused = urllib.error.URLError(ConnectionRefusedError("Connection refused"))

        attempts = [0]

        def flaky_open(_req: urllib.request.Request, timeout: float) -> Any:
            wall[0] -= 7200.0
            attempts[0] += 1
            if attempts[0] <= 2:
                raise refused
            return mock_resp

        with (
            patch("holon_coherence.container.lifecycle.is_container_running", return_value=True),
            patch("holon_coherence.container.lifecycle._urlopen_no_proxy", side_effect=flaky_open) as mock_urlopen,
            patch("holon_coherence.container.lifecycle.time", fake_time),
        ):
            assert wait_for_proxy_ready(8080, timeout=15.0) is True
        assert mock_urlopen.call_count == 3
        assert fake_time.sleep.call_count == 2
        assert fake_time.time.call_count == 0
