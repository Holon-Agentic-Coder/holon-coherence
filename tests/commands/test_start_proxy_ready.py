from __future__ import annotations

import argparse
import email.message
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn, cast

import pytest

from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.local_server_handshake import (
    OLD_PROXY_REFUSAL,
    RECREATED_OLD_PROXY_REFUSAL,
    STARTED_OLD_PROXY_REFUSAL,
)
from holon_coherence.commands.runner import handle_run
from holon_coherence.commands.start import (
    ensure_proxy_running,
    handle_start,
    wait_for_proxy_ready,
)
from holon_coherence.container import proxy_readiness
from holon_coherence.container.docker_run_args import ProxyLifecycleConfig
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.container.proxy_readiness import fetch_capability
from holon_coherence.proxy_capability import capability_document
from tests.recorder import Recorder

START = "holon_coherence.commands.start"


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


def test_capability_probe_returns_the_document_of_a_newer_proxy() -> None:
    asked: list[int] = []

    def read(port: int) -> bytes:
        asked.append(port)
        return b'{"contract_version": 1, "features": ["local-server-names"]}'

    assert fetch_capability(8080, read_fn=read) == capability_document()
    assert asked == [8080]


@pytest.mark.parametrize(
    "answer",
    [
        urllib.error.HTTPError(
            "http://127.0.0.1:8080/holon/api/capability", 404, "Not Found", email.message.Message(), None
        ),
        TimeoutError("timed out"),
        ConnectionRefusedError(),
        urllib.error.URLError("refused"),
    ],
    ids=["404", "hanging-probe", "refused", "url-error"],
)
def test_capability_probe_of_an_older_or_absent_proxy_is_none(answer: BaseException) -> None:
    assert fetch_capability(8080, read_fn=_Raising(answer)) is None


@pytest.mark.parametrize(
    "body", [b"<html>404 page not found</html>", b"\xff\xfe", b""], ids=["html", "binary", "empty"]
)
def test_capability_probe_of_a_non_json_answer_is_none(body: bytes) -> None:
    assert fetch_capability(8080, read_fn=lambda _port: body) is None


def test_capability_probe_reads_the_capability_path_without_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Answer:
        def __enter__(self) -> _Answer:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"features": ["local-server-names"]}'

    urlopen = Recorder.returning(_Answer())
    monkeypatch.setattr(proxy_readiness, "_urlopen_no_proxy", urlopen)
    assert proxy_readiness.fetch_capability(9191) == {"features": ["local-server-names"]}
    (request,), kwargs = urlopen.calls[0]
    assert request.full_url == "http://127.0.0.1:9191/holon/api/capability"
    assert kwargs == {"timeout": proxy_readiness.CAPABILITY_PROBE_TIMEOUT_SECONDS}


class _OldProxyOnThePort:
    def __init__(self) -> None:
        self.old_running = True
        self.new_running = False
        self.launched: list[ProxyLifecycleConfig] = []

    def port_in_use(self, port: int, **_kwargs: object) -> bool:
        return port == 8080 and (self.old_running or self.new_running)

    def fetch(self, port: int) -> object | None:
        return capability_document() if port == 8080 and self.new_running else None

    def stop(self) -> None:
        self.old_running = False

    def launch(self, lifecycle: ProxyLifecycle) -> None:
        self.launched.append(lifecycle.config)
        self.new_running = lifecycle.config.port == 8080 and lifecycle.config.rebuild


class TestOldProxyRefusalNamesAWorkingFix:
    HANDSHAKE = "holon_coherence.commands.local_server_handshake"

    @pytest.fixture
    def host(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _OldProxyOnThePort:
        host = _OldProxyOnThePort()
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        for var in ("HOLON_HOST_LOCAL_HOSTS", "HOLON_PROXY_PORT", "HOLON_COHERENCE_WEB", "HOLON_CONTAINER_NAME"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setattr(f"{self.HANDSHAKE}.fetch_capability", host.fetch)
        monkeypatch.setattr(f"{self.HANDSHAKE}.is_port_in_use", host.port_in_use)
        monkeypatch.setattr(f"{START}.is_port_in_use", host.port_in_use)
        monkeypatch.setattr(f"{START}.is_in_container", Recorder.returning(False))
        monkeypatch.setattr(f"{START}.require_docker_daemon", Recorder.returning(None))
        monkeypatch.setattr(f"{START}.detect_host_addresses", Recorder.returning(()))
        monkeypatch.setattr(ProxyLifecycle, "prepare", Recorder.returning(None))
        monkeypatch.setattr(ProxyLifecycle, "launch", lambda lifecycle: host.launch(lifecycle))
        return host

    @staticmethod
    def _session(execute: Recorder) -> int:
        args = argparse.Namespace(cmd=["claude", "-p", "hi"], proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")
        env_builder: Any = Recorder.returning({})
        exec_proc: Any = execute
        return handle_run(args, env_builder_fn=env_builder, exec_proc_fn=exec_proc)

    def test_refusal_names_stop_then_start_build_and_that_sequence_ends_with_a_new_proxy_on_the_port(
        self, host: _OldProxyOnThePort
    ) -> None:
        execute = Recorder.returning(0)
        with pytest.raises(CommandExit) as exc_info:
            self._session(execute)
        message = exc_info.value.message or ""
        assert message == OLD_PROXY_REFUSAL
        assert message.index("`holon-coherence stop`") < message.index("`holon-coherence start --build`")
        assert "nothing was started and nothing was sent" in message
        assert execute.calls == []

        host.stop()
        start_args = argparse.Namespace(
            command="start",
            port=8080,
            detach=True,
            image="holon-coherence:latest",
            passive=False,
            build=True,
            local_llm_base=None,
            web=False,
            name=None,
        )
        handle_start(start_args)
        (config,) = host.launched
        assert (config.port, config.rebuild) == (8080, True)

        assert self._session(execute) == 0
        assert len(execute.calls) == 1

    def test_start_build_with_the_old_proxy_still_running_does_not_take_its_port(
        self, host: _OldProxyOnThePort, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{START}.find_available_port", Recorder.returning(8090))
        handle_start(
            argparse.Namespace(
                command="start",
                port=8080,
                detach=True,
                image="holon-coherence:latest",
                passive=False,
                build=True,
                local_llm_base=None,
                web=False,
                name=None,
            )
        )
        assert [config.port for config in host.launched] == [8090]
        assert host.fetch(8080) is None

    def test_proxy_started_by_this_command_from_a_stale_image_is_not_called_nothing_started(
        self, host: _OldProxyOnThePort, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(ProxyLifecycle, "start", Recorder.returning(True))
        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=8080, host_local_spec="localhost:11434")
        message = exc_info.value.message or ""
        assert message == STARTED_OLD_PROXY_REFUSAL
        assert "nothing was started" not in message
        assert "the proxy this command started does not understand local server names" in message
        assert "nothing was sent" in message
        assert message.index("`holon-coherence stop`") < message.index("`holon-coherence start --build`")

    def test_reused_old_proxy_is_told_nothing_was_started(
        self, host: _OldProxyOnThePort, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(ProxyLifecycle, "start", Recorder.returning(False))
        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=8080, host_local_spec="localhost:11434")
        assert exc_info.value.message == OLD_PROXY_REFUSAL

    def test_recreated_old_proxy_is_not_called_nothing_started(
        self, host: _OldProxyOnThePort, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_recreate(self: ProxyLifecycle, recreate_if_mismatch: bool = True) -> bool:
            self.last_action = "recreated"
            return False

        monkeypatch.setattr(ProxyLifecycle, "start", fake_recreate)
        with pytest.raises(CommandExit) as exc_info:
            ensure_proxy_running(port=8080, host_local_spec="localhost:11434")
        message = exc_info.value.message or ""
        assert message == RECREATED_OLD_PROXY_REFUSAL
        assert "nothing was started" not in message
        assert "recreated the running proxy container" in message
        assert "nothing was sent" in message
