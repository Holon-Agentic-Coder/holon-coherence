from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.cli import main
from holon_coherence.commands.start import ensure_proxy_running, plan_local_llm_route
from holon_coherence.container.lifecycle import ProxyLifecycle
from holon_coherence.proxy.addon import MITMProxyInterceptor
from holon_coherence.proxy.metrics import CumulativeMetrics
from holon_coherence.proxy.steps.base import RequestContext, RequestInterceptor
from holon_coherence.proxy.steps.route_local_target import adapt_local_protocol
from tests.recorder import Recorder

LIFECYCLE = "holon_coherence.container.lifecycle"
AGENTS = "holon_coherence.commands.agents"
LOCAL_GEMINI_URL = "http://127.0.0.1.nip.io:8080/v1beta/models/gemini-path-model:generateContent"
CLOUD_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent"
GEMINI_BODY: dict[str, Any] = {"contents": [{"role": "user", "parts": [{"text": "hello"}]}]}


@dataclass
class _StubRequest:
    pretty_url: str
    path: str
    text: str
    headers: dict[str, str] = field(default_factory=dict)

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


@dataclass
class _StubFlow:
    request: _StubRequest
    is_gemini_bridged: bool = False


@dataclass
class _StubAddon:
    interceptor: RequestInterceptor = field(default_factory=MITMProxyInterceptor)
    metrics: CumulativeMetrics = field(default_factory=CumulativeMetrics)
    wire_log_dir: str = ""
    total_requests: int = 0
    cache_hits: int = 0
    default_passive: bool = False
    _base_wire_log_dir: str | None = None

    def _proxy_own_ports(self) -> tuple[int, ...]:
        return ()

    def _dump_flow_transaction(self, flow: Any, resp_data: Any, status_code: int = 200, **fields: Any) -> None:
        return None


@dataclass
class _Host:
    run: Recorder
    stop: Recorder


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
    for var in ("AGY_MODEL", "HOLON_LOCAL_MODEL", "HOLON_LOCAL_LLM_BASE", "HOLON_PROXY_PORT", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(f"{LIFECYCLE}.generate_root_ca", Recorder.returning(None))
    return tmp_path


def _fake_host(monkeypatch: pytest.MonkeyPatch, running_model: str | None = None) -> _Host:
    run = Recorder.returning(SimpleNamespace(returncode=0, stdout="", stderr=""))
    stop = Recorder.returning(True)
    running = running_model is not None
    monkeypatch.setattr(f"{LIFECYCLE}.check_docker_daemon", Recorder.returning((True, "")))
    monkeypatch.setattr(f"{LIFECYCLE}.is_port_in_use", Recorder(True, False, False) if running else Recorder(False))
    monkeypatch.setattr(f"{LIFECYCLE}.is_container_running", Recorder.returning(running))
    monkeypatch.setattr(f"{LIFECYCLE}.is_container_bound_to_port", Recorder.returning(running))
    monkeypatch.setattr(f"{LIFECYCLE}.container_host_local_spec", Recorder.returning(_local_route_spec()))
    monkeypatch.setattr(f"{LIFECYCLE}.container_local_model", Recorder.returning(running_model))
    monkeypatch.setattr(f"{LIFECYCLE}.ensure_docker_image", Recorder.returning(None))
    monkeypatch.setattr(ProxyLifecycle, "wait_until_ready", Recorder.returning(True))
    monkeypatch.setattr(ProxyLifecycle, "stop", stop)
    monkeypatch.setattr(f"{AGENTS}.resolve_agent_binary", Recorder.returning("/bin/agy"))
    monkeypatch.setattr(f"{AGENTS}.probe_host_local_reachable", Recorder.returning((True, "")))
    monkeypatch.setattr("holon_coherence.commands.start.detect_host_addresses", Recorder.returning(()))
    monkeypatch.setattr(f"{AGENTS}.execute_interactive_process", Recorder.returning(0))
    monkeypatch.setattr(subprocess, "run", run)
    return _Host(run=run, stop=stop)


def _local_route_spec() -> str:
    route = plan_local_llm_route("localhost:8081", detect_addrs_fn=lambda: ())
    assert route is not None
    return route.container_env_value


def _run_cli(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(argv)
    assert exc_info.value.code == 0


def _docker_run_cmds(host: _Host) -> list[list[str]]:
    return [call[0][0] for call in host.run.calls if call[0][0][:2] == ["docker", "run"]]


def _container_env(docker_cmd: list[str]) -> dict[str, str]:
    pairs = (docker_cmd[index + 1] for index, token in enumerate(docker_cmd[:-1]) if token == "-e")
    return dict(pair.split("=", 1) for pair in pairs)


def _context(url: str, *, is_local: bool) -> RequestContext:
    path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
    request = _StubRequest(pretty_url=url, path=path, text=json.dumps(GEMINI_BODY))
    return RequestContext(
        addon=_StubAddon(),
        flow=_StubFlow(request=request),
        url=url,
        provider="gemini",
        is_local=is_local,
        data=json.loads(json.dumps(GEMINI_BODY)),
    )


def _forwarded_model(container_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.delenv("AGY_MODEL", raising=False)
    if "HOLON_LOCAL_MODEL" in container_env:
        monkeypatch.setenv("HOLON_LOCAL_MODEL", container_env["HOLON_LOCAL_MODEL"])
    else:
        monkeypatch.delenv("HOLON_LOCAL_MODEL", raising=False)
    ctx = _context(LOCAL_GEMINI_URL, is_local=True)
    adapt_local_protocol(ctx)
    model: str = json.loads(ctx.flow.request.text)["model"]
    return model


def _start_local_proxy(local_model: str) -> None:
    ensure_proxy_running(port=8080, host_local_spec=_local_route_spec(), local_model=local_model)


@pytest.mark.usefixtures("isolated_home")
def test_agy_with_local_endpoint_starts_no_container_and_forwards_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    host = _fake_host(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        main(["agy", "--local-llm-base", "localhost:8081", "--model", "qwen-x"])
    assert exc_info.value.code != 0
    assert host.run.calls == []
    assert _docker_run_cmds(host) == []
    assert host.stop.calls == []
    assert "no verified way" in capsys.readouterr().err


@pytest.mark.usefixtures("isolated_home")
def test_declared_model_reaches_forwarded_request_through_container_env(monkeypatch: pytest.MonkeyPatch) -> None:
    host = _fake_host(monkeypatch)
    _start_local_proxy("qwen-x")
    (docker_cmd,) = _docker_run_cmds(host)
    container_env = _container_env(docker_cmd)
    assert container_env["HOLON_LOCAL_MODEL"] == "qwen-x"
    assert _forwarded_model(container_env, monkeypatch) == "qwen-x"


@pytest.mark.usefixtures("isolated_home")
def test_second_start_with_other_id_recreates_and_forwards_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    host = _fake_host(monkeypatch, running_model="qwen-x")
    _start_local_proxy("llama-y")
    assert len(host.stop.calls) == 1
    out = capsys.readouterr().out
    assert "'qwen-x'" in out
    assert "'llama-y'" in out
    (docker_cmd,) = _docker_run_cmds(host)
    container_env = _container_env(docker_cmd)
    assert container_env["HOLON_LOCAL_MODEL"] == "llama-y"
    assert _forwarded_model(container_env, monkeypatch) == "llama-y"


@pytest.mark.usefixtures("isolated_home")
def test_same_id_reuses_running_container(monkeypatch: pytest.MonkeyPatch) -> None:
    host = _fake_host(monkeypatch, running_model="qwen-x")
    _start_local_proxy("qwen-x")
    assert host.stop.calls == []
    assert _docker_run_cmds(host) == []


@pytest.mark.usefixtures("isolated_home")
def test_no_local_endpoint_leaves_container_and_cloud_gemini_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    host = _fake_host(monkeypatch)
    _run_cli(["agy", "--model", "qwen-x"])
    (docker_cmd,) = _docker_run_cmds(host)
    assert "HOLON_LOCAL_MODEL" not in _container_env(docker_cmd)

    ctx = _context(CLOUD_GEMINI_URL, is_local=False)
    original_text = ctx.flow.request.text
    original_path = ctx.flow.request.path
    adapt_local_protocol(ctx)
    assert ctx.flow.request.text == original_text
    assert ctx.flow.request.path == original_path
