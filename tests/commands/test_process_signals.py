from __future__ import annotations

import io
import signal
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import pytest

from holon_coherence.commands import process_signals, runner


class FakeStream:
    def __init__(self, *, tty: bool = False, fileno: Any = 0) -> None:
        self._tty = tty
        self._fileno = fileno

    def isatty(self) -> bool:
        return self._tty

    def fileno(self) -> int:
        if isinstance(self._fileno, BaseException):
            raise self._fileno
        descriptor: int = self._fileno
        return descriptor


class FakeProc:
    def __init__(self, polls: list[int | None], returncode: int | None, wait_effects: list[Any] | None = None) -> None:
        self._polls = list(polls)
        self.returncode = returncode
        self._wait_effects = list(wait_effects or [])
        self.sent: list[int] = []
        self.send_error: BaseException | None = None

    def poll(self) -> int | None:
        return self._polls.pop(0) if len(self._polls) > 1 else self._polls[0]

    def wait(self) -> None:
        if self._wait_effects:
            effect = self._wait_effects.pop(0)
            if effect is not None:
                raise effect

    def send_signal(self, sig: int) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.sent.append(sig)


class SignalRecorder:
    def __init__(self, fail_on_install: set[int] | None = None) -> None:
        self.calls: list[tuple[int, Any]] = []
        self.handlers: dict[int, Any] = {}
        self._fail_on_install = fail_on_install or set()

    def previous(self, sig: int) -> str:
        return f"old-{int(sig)}"

    def __call__(self, sig: int, handler: Any) -> Any:
        self.calls.append((sig, handler))
        if sig in self._fail_on_install and callable(handler) and handler is not signal.SIG_IGN:
            raise ValueError("not main thread")
        previous = self.handlers.get(sig, self.previous(sig))
        self.handlers[sig] = handler
        return previous


def _install(
    monkeypatch: pytest.MonkeyPatch,
    proc: FakeProc | BaseException,
    *,
    stdin: Any = None,
    streams: tuple[Any, Any] | None = None,
    recorder: SignalRecorder | None = None,
) -> tuple[list[dict[str, Any]], SignalRecorder]:
    popen_calls: list[dict[str, Any]] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> FakeProc:
        popen_calls.append({"cmd": cmd, **kwargs})
        if isinstance(proc, BaseException):
            raise proc
        return proc

    recorder = recorder or SignalRecorder()
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(signal, "signal", recorder)
    monkeypatch.setattr(sys, "stdin", FakeStream(tty=False) if stdin is None else stdin)
    stdout, stderr = streams or (FakeStream(fileno=1), FakeStream(fileno=2))
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    return popen_calls, recorder


def _forward_signals(*, with_sigint: bool) -> list[int]:
    sigs: list[int] = [signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        sigs.append(signal.SIGHUP)
    if hasattr(signal, "SIGWINCH"):
        sigs.append(signal.SIGWINCH)
    if with_sigint:
        sigs.append(signal.SIGINT)
    return sigs


def test_popen_receives_real_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    stdin, stdout, stderr = FakeStream(fileno=0), FakeStream(fileno=1), FakeStream(fileno=2)
    calls, _ = _install(monkeypatch, FakeProc([None, 0], 0), stdin=stdin, streams=(stdout, stderr))
    assert runner.execute_interactive_process(["cmd", "arg"], {"K": "V"}) == 0
    assert calls == [{"cmd": ["cmd", "arg"], "env": {"K": "V"}, "stdin": stdin, "stdout": stdout, "stderr": stderr}]


@pytest.mark.parametrize(
    "fileno", [ValueError("closed"), AttributeError("nope"), OSError("bad fd"), -1], ids=["value", "attr", "os", "neg"]
)
def test_popen_falls_back_to_pipe(monkeypatch: pytest.MonkeyPatch, fileno: Any) -> None:
    bad = FakeStream(fileno=fileno)
    calls, _ = _install(monkeypatch, FakeProc([0], 0), stdin=bad, streams=(bad, bad))
    runner.execute_interactive_process(["cmd"], {})
    assert (calls[0]["stdin"], calls[0]["stdout"], calls[0]["stderr"]) == (subprocess.PIPE,) * 3


def test_popen_none_stream_falls_back_to_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, _ = _install(monkeypatch, FakeProc([0], 0))
    monkeypatch.setattr(sys, "stdout", None)
    runner.execute_interactive_process(["cmd"], {})
    assert calls[0]["stdout"] == subprocess.PIPE


def test_launch_failure_returns_126_without_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    err = io.StringIO()
    _, recorder = _install(monkeypatch, PermissionError("denied"), streams=(FakeStream(fileno=1), err))
    assert runner.execute_interactive_process(["/bin/x"], {}) == 126
    assert err.getvalue() == "Error: Failed to execute '/bin/x': denied\n"
    assert recorder.calls == []


@pytest.mark.parametrize(("returncode", "expected"), [(0, 0), (3, 3), (-15, 143), (-2, 130), (None, 0)])
def test_return_code_mapping(monkeypatch: pytest.MonkeyPatch, returncode: int | None, expected: int) -> None:
    _install(monkeypatch, FakeProc([None, 1], returncode))
    assert runner.execute_interactive_process(["cmd"], {}) == expected


def _handler_of(recorder: SignalRecorder, index: int) -> Callable[[int, Any], None]:
    handler: Callable[[int, Any], None] = recorder.calls[index][1]
    return handler


def test_non_tty_forwards_sigint_and_restores_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    _, recorder = _install(monkeypatch, FakeProc([None, 0], 0), stdin=FakeStream(tty=False))
    runner.execute_interactive_process(["cmd"], {})
    sigs = _forward_signals(with_sigint=True)
    installs = recorder.calls[: len(sigs)]
    restores = recorder.calls[len(sigs) :]
    assert [sig for sig, _ in installs] == sigs
    assert len({id(handler) for _, handler in installs}) == 1
    assert callable(installs[0][1])
    assert restores == [(sig, recorder.previous(sig)) for sig in sigs]


def test_tty_ignores_sigint_first_and_restores_it_first(monkeypatch: pytest.MonkeyPatch) -> None:
    _, recorder = _install(monkeypatch, FakeProc([None, 0], 0), stdin=FakeStream(tty=True))
    runner.execute_interactive_process(["cmd"], {})
    sigs = _forward_signals(with_sigint=False)
    assert recorder.calls[0] == (signal.SIGINT, signal.SIG_IGN)
    installs = recorder.calls[1 : 1 + len(sigs)]
    assert [sig for sig, _ in installs] == sigs
    assert signal.SIGINT not in [sig for sig, _ in installs]
    restores = recorder.calls[1 + len(sigs) :]
    assert restores == [(sig, recorder.previous(sig)) for sig in [signal.SIGINT, *sigs]]


def test_missing_optional_signals_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _, recorder = _install(monkeypatch, FakeProc([None, 0], 0), stdin=FakeStream(tty=False))
    monkeypatch.delattr(signal, "SIGHUP", raising=False)
    monkeypatch.delattr(signal, "SIGWINCH", raising=False)
    runner.execute_interactive_process(["cmd"], {})
    expected = [signal.SIGTERM, signal.SIGINT]
    assert [sig for sig, _ in recorder.calls] == expected + expected


def test_forwarder_sends_only_while_child_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = FakeProc([None, 0], 0)
    _, recorder = _install(monkeypatch, proc)
    runner.execute_interactive_process(["cmd"], {})
    forward = _handler_of(recorder, 0)
    forward(signal.SIGTERM, None)
    assert proc.sent == []
    proc._polls = [None]
    forward(signal.SIGTERM, None)
    proc.send_error = ProcessLookupError()
    forward(signal.SIGHUP, None)
    assert proc.sent == [signal.SIGTERM]


def test_install_failure_is_tolerated_and_not_restored(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = SignalRecorder(fail_on_install={signal.SIGTERM})
    _, recorder = _install(monkeypatch, FakeProc([None, 0], 0), recorder=recorder)
    assert runner.execute_interactive_process(["cmd"], {}) == 0
    sigs = _forward_signals(with_sigint=True)
    restored = [sig for sig, _ in recorder.calls[len(sigs) :]]
    assert restored == sigs[1:]


def test_keyboard_interrupt_keeps_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = FakeProc([None, None, None, 0], 5, wait_effects=[KeyboardInterrupt(), KeyboardInterrupt(), None])
    _install(monkeypatch, proc)
    assert runner.execute_interactive_process(["cmd"], {}) == 5
    assert proc._wait_effects == []


def test_handlers_restored_when_wait_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = FakeProc([None], None, wait_effects=[RuntimeError("boom")])
    _, recorder = _install(monkeypatch, proc)
    with pytest.raises(RuntimeError, match="boom"):
        runner.execute_interactive_process(["cmd"], {})
    sigs = _forward_signals(with_sigint=True)
    assert recorder.calls[len(sigs) :] == [(sig, recorder.previous(sig)) for sig in sigs]


@pytest.mark.parametrize(
    ("stream", "expected"),
    [
        (None, -1),
        (FakeStream(fileno=ValueError("closed")), -1),
        (FakeStream(fileno=AttributeError("nope")), -1),
        (FakeStream(fileno=OSError("bad")), -1),
        (FakeStream(fileno=-3), -1),
    ],
)
def test_real_fd_fallbacks(stream: Any, expected: int) -> None:
    assert process_signals.real_fd(stream, expected) == expected


def test_real_fd_returns_valid_stream() -> None:
    stream = FakeStream(fileno=0)
    assert process_signals.real_fd(stream, -1) is stream


def test_forwarded_signals_without_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = SignalRecorder()
    monkeypatch.setattr(signal, "signal", recorder)
    assert process_signals.forwarded_signals(FakeStream(tty=False)) == (_forward_signals(with_sigint=True), {})
    assert process_signals.forwarded_signals(None) == (_forward_signals(with_sigint=True), {})
    assert recorder.calls == []


def test_forwarded_signals_with_tty_ignores_sigint(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = SignalRecorder()
    monkeypatch.setattr(signal, "signal", recorder)
    signals, old = process_signals.forwarded_signals(FakeStream(tty=True))
    assert signals == _forward_signals(with_sigint=False)
    assert old == {signal.SIGINT: recorder.previous(signal.SIGINT)}
    assert recorder.calls == [(signal.SIGINT, signal.SIG_IGN)]


def test_forwarded_signals_without_optional_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(signal, "SIGHUP", raising=False)
    monkeypatch.delattr(signal, "SIGWINCH", raising=False)
    assert process_signals.forwarded_signals(FakeStream(tty=False))[0] == [signal.SIGTERM, signal.SIGINT]


def test_install_failure_is_suppressed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = SignalRecorder(fail_on_install={signal.SIGTERM})
    monkeypatch.setattr(signal, "signal", recorder)
    old: dict[int, Any] = {}
    process_signals.install_handlers([signal.SIGTERM, signal.SIGINT], lambda sig, frame: None, old)
    assert old == {signal.SIGINT: recorder.previous(signal.SIGINT)}


def test_restore_handlers_keeps_insertion_order(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = SignalRecorder(fail_on_install={signal.SIGTERM})
    monkeypatch.setattr(signal, "signal", recorder)
    process_signals.restore_handlers({signal.SIGINT: "a", signal.SIGTERM: "b"})
    assert recorder.calls == [(signal.SIGINT, "a"), (signal.SIGTERM, "b")]
