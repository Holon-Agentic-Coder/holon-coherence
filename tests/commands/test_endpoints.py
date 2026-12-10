from __future__ import annotations

import ast
import json
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import holon_coherence.commands.docker_ops as docker_ops
import holon_coherence.commands.endpoints as endpoints_mod
import holon_coherence.container.docker_probe as docker_probe
from holon_coherence.cli import main
from holon_coherence.commands.docker_ops import get_container_web_token
from holon_coherence.commands.endpoints import (
    ExposedEndpoints,
    format_endpoint_rows,
    inspector_url,
    print_endpoints,
    resolve_container_endpoints,
)
from holon_coherence.commands.metrics import handle_metrics
from tests.recorder import Recorder

EP = "holon_coherence.commands.endpoints"
WT = "holon_coherence.commands.web_token"


def _returns(value: object) -> Any:
    return lambda *_a, **_k: value


def _refuse(*_a: object, **_k: object) -> Any:
    raise urllib.error.URLError("refused")


class _EmptyMetricsResponse:
    status = 200

    def read(self) -> bytes:
        return json.dumps({}).encode("utf-8")

    def __enter__(self) -> _EmptyMetricsResponse:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class TestEndpointsFormatting:
    def test_inspector_url_omits_token(self) -> None:
        url = inspector_url(8081, "secret-tok")
        assert url == "http://127.0.0.1:8081/"
        assert "?token=" not in url
        assert "secret-tok" not in url

    def test_format_endpoint_rows_alignment(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=8080, web_port=8081, web_token="secret-tok"))
        assert rows == [
            "  Proxy Listen Address         : 127.0.0.1:8080",
            "  Coherence Live Dashboard     : http://127.0.0.1:8080/holon/",
            (
                "  mitmweb Req/Resp Inspector   : http://127.0.0.1:8081/ "
                "(recover token with: docker exec <container> sh -c 'cat \"$HOME/.holon/web-token\"')"
            ),
        ]
        assert "?token=" not in rows[2]
        assert "secret-tok" not in rows[2]

    def test_format_endpoint_rows_without_token_gives_a_hint_not_a_url(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=8080, web_port=8081, web_token=None))
        assert "?token=" not in rows[2]
        assert "running on 127.0.0.1:8081 (token unavailable; recover it with: " in rows[2]
        assert "docker exec <container> sh -c 'cat \"$HOME/.holon/web-token\"'" in rows[2]
        no_token = ExposedEndpoints(proxy_port=8080, web_port=8081, web_token=None)
        named = format_endpoint_rows(no_token, container_name="a")
        assert "docker exec a sh -c" in named[2]

    def test_format_endpoint_rows_when_down(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=None, web_port=None, web_token="stale"))
        assert all(row.endswith(": not running") for row in rows)

    def test_print_endpoints(self, capsys: pytest.CaptureFixture[str]) -> None:
        print_endpoints(ExposedEndpoints(proxy_port=8080, web_port=None, web_token=None))
        out = capsys.readouterr().out
        assert "Exposed Endpoints" in out
        assert "127.0.0.1:8080" in out
        assert "not running" in out


class TestResolveContainerEndpoints:
    def test_resolve_container_endpoints_when_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", lambda _n, p: p)
        monkeypatch.setattr(f"{EP}.get_container_web_token", _returns("tok-val"))
        eps = resolve_container_endpoints("my-box")
        assert eps.proxy_port == 8080
        assert eps.web_port == 8081
        assert eps.web_token == "tok-val"

    def test_resolve_container_endpoints_when_not_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(False))
        eps = resolve_container_endpoints("my-box")
        assert eps.proxy_port is None
        assert eps.web_port is None
        assert eps.web_token is None

    def test_resolve_container_endpoints_headless(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", lambda _n, p: 8080 if p == 8080 else None)
        eps = resolve_container_endpoints("my-box")
        assert eps.proxy_port == 8080
        assert eps.web_port is None
        assert eps.web_token is None


class TestEndpointReporting:
    @staticmethod
    def _mapped_ports(mapping: dict[int, int | None]) -> Any:
        return lambda _name, container_port: mapping.get(container_port)

    def test_format_endpoint_rows_alignment(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=8080, web_port=8081, web_token="secret-tok"))
        assert rows == [
            "  Proxy Listen Address         : 127.0.0.1:8080",
            "  Coherence Live Dashboard     : http://127.0.0.1:8080/holon/",
            (
                "  mitmweb Req/Resp Inspector   : http://127.0.0.1:8081/ "
                "(recover token with: docker exec <container> sh -c 'cat \"$HOME/.holon/web-token\"')"
            ),
        ]
        assert "?token=" not in rows[2]
        assert "secret-tok" not in rows[2]

    def test_format_endpoint_rows_without_token_gives_a_hint_not_a_url(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=8080, web_port=8081, web_token=None))
        assert "?token=" not in rows[2]
        assert "running on 127.0.0.1:8081 (token unavailable; recover it with: " in rows[2]
        assert "docker exec <container> sh -c 'cat \"$HOME/.holon/web-token\"'" in rows[2]
        no_token = ExposedEndpoints(proxy_port=8080, web_port=8081, web_token=None)
        named = format_endpoint_rows(no_token, container_name="a")
        assert "docker exec a sh -c" in named[2]

    def test_format_endpoint_rows_when_down(self) -> None:
        rows = format_endpoint_rows(ExposedEndpoints(proxy_port=None, web_port=None, web_token="stale"))
        assert all(row.endswith(": not running") for row in rows)

    def test_status_prints_all_endpoints_when_running(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.docker_ops.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", self._mapped_ports({8080: 8080, 8081: 8082}))
        monkeypatch.setattr(f"{EP}.get_container_web_token", _returns("secret-tok"))
        monkeypatch.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0)))
        monkeypatch.setattr("urllib.request.urlopen", _refuse)
        main(["status"])
        out = capsys.readouterr().out
        assert "Proxy Listen Address         : 127.0.0.1:8080" in out
        assert "Coherence Live Dashboard     : http://127.0.0.1:8080/holon/" in out
        assert (
            "mitmweb Req/Resp Inspector   : http://127.0.0.1:8082/ "
            "(recover token with: docker exec holon-coherence-proxy sh -c 'cat \"$HOME/.holon/web-token\"')"
        ) in out
        assert "?token=" not in out
        assert "secret-tok" not in out

    def test_status_reports_inspector_not_running_without_stale_url(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.docker_ops.is_container_running", _returns(False))
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(False))
        monkeypatch.setattr(f"{WT}.get_active_web_token", _returns("stale-token"))
        monkeypatch.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0)))
        main(["status"])
        out = capsys.readouterr().out
        assert "mitmweb inspector: not running" in out
        assert "?token=" not in out
        assert "stale-token" not in out

    def test_status_headless_container_reports_inspector_not_running(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.commands.docker_ops.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", self._mapped_ports({8080: 8080}))
        monkeypatch.setattr(f"{WT}.get_active_web_token", _returns("stale-token"))
        monkeypatch.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0)))
        monkeypatch.setattr("urllib.request.urlopen", _refuse)
        main(["status"])
        out = capsys.readouterr().out
        assert "Proxy Listen Address         : 127.0.0.1:8080" in out
        assert "mitmweb Req/Resp Inspector   : not running (headless; enable with --web or HOLON_COHERENCE_WEB=1)" in (
            out
        )
        assert "stale-token" not in out

    def test_metrics_table_prints_all_endpoints(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: _EmptyMetricsResponse())
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", self._mapped_ports({8080: 8080, 8081: 8083}))
        monkeypatch.setattr(f"{EP}.get_container_web_token", _returns("secret-tok"))
        assert handle_metrics(port=9000) == 0
        out = capsys.readouterr().out
        assert "Proxy Listen Address         : 127.0.0.1:9000" in out
        assert "Coherence Live Dashboard     : http://127.0.0.1:9000/holon/" in out
        assert (
            "mitmweb Req/Resp Inspector   : http://127.0.0.1:8083/ "
            "(recover token with: docker exec holon-coherence-proxy sh -c 'cat \"$HOME/.holon/web-token\"')"
        ) in out
        assert "?token=" not in out
        assert "secret-tok" not in out

    def test_metrics_json_does_not_include_token(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: _EmptyMetricsResponse())
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", self._mapped_ports({8080: 8080, 8081: 8081}))
        monkeypatch.setattr(f"{EP}.get_container_web_token", _returns("tok-secret"))
        assert handle_metrics(port=8080, json_output=True) == 0
        out = capsys.readouterr().out
        assert "tok-secret" not in out
        assert json.loads(out) == {}

    def test_metrics_down_reports_inspector_not_running(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("urllib.request.urlopen", _refuse)
        monkeypatch.setattr(f"{WT}.get_active_web_token", _returns("stale-token"))
        assert handle_metrics(port=8080) == 1
        out = capsys.readouterr().out
        assert "PROXY STATUS: DOWN" in out
        assert "mitmweb inspector: not running" in out
        assert "stale-token" not in out

    def test_web_token_prints_resolved_inspector_url(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{WT}.get_container_web_token", _returns("tok"))
        monkeypatch.setattr(f"{WT}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{WT}.get_container_mapped_port", self._mapped_ports({8081: 8084}))
        with pytest.raises(SystemExit) as exc:
            main(["web-token"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "Active mitmweb inspector token: tok" in out
        assert "mitmweb Req/Resp Inspector: http://127.0.0.1:8084/" in out
        assert "?token=" not in out

    @pytest.mark.parametrize("command", ["web-token", "web-key"])
    def test_web_token_name_selects_container(
        self, command: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ports = {"a": {8081: 8081}, "b": {8081: 8091}}
        tokens = {"a": "tok-a", "b": "tok-b"}
        monkeypatch.setattr(f"{WT}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{WT}.get_container_mapped_port", lambda name, port: ports[name][port])
        monkeypatch.setattr(f"{WT}.get_container_web_token", lambda name: tokens[name])
        with pytest.raises(SystemExit) as exc:
            main([command, "--name", "b"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "Active mitmweb inspector token: tok-b" in out
        assert "http://127.0.0.1:8091/" in out
        assert "?token=" not in out
        assert "tok-a" not in out

    def test_web_token_unavailable_names_recovery_command(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{WT}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{WT}.get_container_mapped_port", self._mapped_ports({8081: 8081}))
        monkeypatch.setattr(f"{WT}.get_container_web_token", _returns(None))
        with pytest.raises(SystemExit) as exc:
            main(["web-token", "--name", "manual-proxy"])
        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert "token unavailable for container 'manual-proxy'" in out
        assert "docker exec manual-proxy sh -c 'cat \"$HOME/.holon/web-token\"'" in out
        assert "?token=" not in out

    def test_two_named_containers_each_report_their_own_token(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ports = {"a": {8080: 8080, 8081: 8081}, "b": {8080: 8090, 8081: 8091}}
        tokens = {"a": "tok-a", "b": "tok-b"}
        monkeypatch.setattr("holon_coherence.commands.docker_ops.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{WT}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{EP}.get_container_mapped_port", lambda name, port: ports[name][port])
        monkeypatch.setattr(f"{WT}.get_container_mapped_port", lambda name, port: ports[name][port])
        monkeypatch.setattr(f"{EP}.get_container_web_token", lambda name: tokens[name])
        monkeypatch.setattr(f"{WT}.get_container_web_token", lambda name: tokens[name])
        monkeypatch.setattr(f"{WT}.get_active_web_token", _returns("tok-b"))
        monkeypatch.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0)))
        monkeypatch.setattr("urllib.request.urlopen", _refuse)
        main(["status", "--name", "a"])
        out_a = capsys.readouterr().out
        main(["status", "--name", "b"])
        out_b = capsys.readouterr().out
        monkeypatch.setenv("HOLON_CONTAINER_NAME", "a")
        with pytest.raises(SystemExit) as exc:
            main(["web-token"])
        out_web_a = capsys.readouterr().out
        assert (
            "mitmweb Req/Resp Inspector   : http://127.0.0.1:8081/ "
            "(recover token with: docker exec a sh -c 'cat \"$HOME/.holon/web-token\"')"
        ) in out_a
        assert "?token=" not in out_a
        assert "tok-a" not in out_a
        assert "tok-b" not in out_a
        assert (
            "mitmweb Req/Resp Inspector   : http://127.0.0.1:8091/ "
            "(recover token with: docker exec b sh -c 'cat \"$HOME/.holon/web-token\"')"
        ) in out_b
        assert "?token=" not in out_b
        assert "tok-a" not in out_b
        assert "tok-b" not in out_b
        assert exc.value.code == 0
        assert "Active mitmweb inspector token: tok-a" in out_web_a
        assert "mitmweb Req/Resp Inspector: http://127.0.0.1:8081/" in out_web_a
        assert "?token=" not in out_web_a
        assert "tok-b" not in out_web_a

    def test_web_token_running_inspector_without_container_token_gives_no_stale_url(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(f"{WT}.is_container_running", _returns(True))
        monkeypatch.setattr(f"{WT}.get_container_mapped_port", self._mapped_ports({8081: 8081}))
        monkeypatch.setattr(f"{WT}.get_container_web_token", _returns(None))
        monkeypatch.setattr(f"{WT}.get_active_web_token", _returns("stale-token"))
        with pytest.raises(SystemExit) as exc:
            main(["web-token"])
        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert "token unavailable for container 'holon-coherence-proxy'" in out
        assert "stale-token" not in out
        assert "?token=" not in out

    def test_get_container_web_token_reads_container_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        env = '["PATH=/usr/bin","HOLON_COHERENCE_WEB_PASSWORD=tok-from-env","OTHER=x"]\n'
        run = Recorder(
            SimpleNamespace(returncode=0, stdout=env),
            SimpleNamespace(returncode=0, stdout='["PATH=/usr/bin"]'),
            SimpleNamespace(returncode=1, stdout=""),
            FileNotFoundError("docker"),
        )
        monkeypatch.setattr("subprocess.run", run)
        assert get_container_web_token("a") == "tok-from-env"
        assert run.calls[-1][0][0] == ["docker", "inspect", "-f", "{{json .Config.Env}}", "a"]
        assert get_container_web_token("a") is None
        assert get_container_web_token("a") is None
        assert get_container_web_token("a") is None
        assert len(run.calls) == 4


class TestEndpointsAcyclicBoundary:
    def test_endpoints_module_has_zero_imports_from_docker_ops(self) -> None:
        source_path = Path(endpoints_mod.__file__)
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "docker_ops" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                if node.module is not None:
                    assert "docker_ops" not in node.module
                for alias in node.names:
                    assert "docker_ops" not in alias.name

    def test_docker_ops_reexports_endpoints_container_helpers(self) -> None:
        assert docker_ops.is_container_running is endpoints_mod.is_container_running
        assert docker_ops.get_container_mapped_port is endpoints_mod.get_container_mapped_port
        assert docker_ops.get_container_web_token is endpoints_mod.get_container_web_token
        assert docker_ops.WEB_PASSWORD_ENV_VAR == endpoints_mod.WEB_PASSWORD_ENV_VAR

    def test_endpoints_container_helpers_work_directly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        with monkeypatch.context() as m:
            m.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0, stdout="true\n")))
            assert endpoints_mod.is_container_running("direct-box") is True
        with monkeypatch.context() as m:
            m.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0, stdout="127.0.0.1:8085\n")))
            assert endpoints_mod.get_container_mapped_port("direct-box", 8080) == 8085
        env = '["HOLON_COHERENCE_WEB_PASSWORD=direct-tok"]\n'
        with monkeypatch.context() as m:
            m.setattr("subprocess.run", _returns(SimpleNamespace(returncode=0, stdout=env)))
            assert endpoints_mod.get_container_web_token("direct-box") == "direct-tok"


class TestEndpointsEnvSettings:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (None, "holon-coherence-proxy"),
            ("box", "box"),
            ("  box  ", "box"),
            ("", "holon-coherence-proxy"),
            ("  ", "holon-coherence-proxy"),
        ],
    )
    def test_get_container_name_reads_settings(
        self, raw: str | None, expected: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if raw is None:
            monkeypatch.delenv("HOLON_CONTAINER_NAME", raising=False)
        else:
            monkeypatch.setenv("HOLON_CONTAINER_NAME", raw)
        assert endpoints_mod.get_container_name() == expected
        assert endpoints_mod.get_container_name("explicit") == "explicit"

    def test_docker_probe_is_reused(self) -> None:
        assert endpoints_mod.is_container_running is docker_probe.is_container_running
        assert endpoints_mod.get_container_name is docker_probe.get_container_name
        assert endpoints_mod.DOCKER_CMD_TIMEOUT_SECONDS is docker_probe.DOCKER_CMD_TIMEOUT_SECONDS
        assert endpoints_mod.CONTAINER_PROXY_PORT is docker_probe.CONTAINER_PROXY_PORT

    def test_is_container_running_defaults_to_env_container_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_CONTAINER_NAME", "env-box")
        run = Recorder(SimpleNamespace(returncode=0, stdout="true\n"))
        monkeypatch.setattr("subprocess.run", run)
        assert endpoints_mod.is_container_running() is True
        assert run.calls[-1][0][0][-1] == "env-box"
