from __future__ import annotations

import argparse
import io
import os
import signal
import ssl
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from holon_coherence.cli import main
from holon_coherence.command_errors import CommandExit
from holon_coherence.commands.agents import build_agent_env
from holon_coherence.commands.ca import CA_ENV_VARS, find_system_ca_bundle, get_or_create_merged_ca_bundle
from holon_coherence.commands.runner import (
    NO_PROXY_HOSTS,
    build_proxy_env,
    execute_interactive_process,
    handle,
    handle_run,
    register,
)
from holon_coherence.proxy_capability import capability_document
from tests.recorder import Recorder

_MERGE = "holon_coherence.commands.runner.get_or_create_merged_ca_bundle"
_FIND_SYSTEM_CA = "holon_coherence.commands.ca.find_system_ca_bundle"


class _FakeProc:
    def __init__(self, poll: Recorder, returncode: int, send_error: OSError | None = None) -> None:
        self.poll = poll
        self.wait: Callable[[], object] = Recorder.returning(None)
        self.returncode = returncode
        self.send_error = send_error
        self.sent_signals: list[int] = []

    def send_signal(self, sig: int) -> None:
        self.sent_signals.append(sig)
        if self.send_error is not None:
            raise self.send_error


def _install_popen(monkeypatch: pytest.MonkeyPatch, proc: _FakeProc) -> Recorder:
    popen = Recorder.returning(proc)
    monkeypatch.setattr(subprocess, "Popen", popen)
    return popen


def _install_forwarding_signal(
    monkeypatch: pytest.MonkeyPatch, proc: _FakeProc, forwarded: int, isatty: bool | None
) -> None:
    captured_handler: dict[int, Any] = {}

    def fake_signal(sig: int, handler: Any) -> Any:
        captured_handler[sig] = handler
        return signal.SIG_DFL

    def fake_wait() -> int:
        if forwarded in captured_handler:
            captured_handler[forwarded](forwarded, None)
        proc.poll = Recorder.returning(0)
        return 0

    proc.wait = fake_wait
    monkeypatch.setattr(subprocess, "Popen", Recorder.returning(proc))
    if isatty is not None:
        monkeypatch.setattr(sys.stdin, "isatty", Recorder.returning(isatty))
    monkeypatch.setattr(signal, "signal", fake_signal)


class TestBuildProxyEnv:
    def test_build_proxy_env_sets_all_proxy_vars_and_node_extra_ca_certs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)  # why: ambient proxy vars must not leak into exact-match assertions
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(_MERGE, Recorder.returning("/path/merged.crt"))
        env = build_proxy_env("http://127.0.0.1:8888")
        assert env["HTTP_PROXY"] == "http://127.0.0.1:8888"
        assert env["HTTPS_PROXY"] == "http://127.0.0.1:8888"
        assert env["ALL_PROXY"] == "http://127.0.0.1:8888"
        assert env["http_proxy"] == "http://127.0.0.1:8888"
        assert env["https_proxy"] == "http://127.0.0.1:8888"
        assert env["all_proxy"] == "http://127.0.0.1:8888"
        assert env["NO_PROXY"] == NO_PROXY_HOSTS
        assert env["no_proxy"] == NO_PROXY_HOSTS
        assert env["SSL_CERT_FILE"] == "/path/merged.crt"
        assert env["REQUESTS_CA_BUNDLE"] == "/path/merged.crt"
        assert env["CURL_CA_BUNDLE"] == "/path/merged.crt"
        assert env["NODE_EXTRA_CA_CERTS"] == "/path/merged.crt"
        assert env["GIT_SSL_CAINFO"] == "/path/merged.crt"

    def test_build_proxy_env_custom_ca_path_and_alt_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_exists(path: str) -> bool:
            return path == "/custom/dir/holon-root-ca.crt"

        merge = Recorder.returning("/alt/merged.crt")
        monkeypatch.setattr(os.path, "exists", fake_exists)
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888", "/custom/dir/mitmproxy-ca-cert.pem")
        assert env["NODE_EXTRA_CA_CERTS"] == "/alt/merged.crt"
        assert merge.calls == [(("/custom/dir/holon-root-ca.crt",), {})]

    def test_build_proxy_env_default_ca_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected_root_ca = os.path.expanduser("~/.holon/certs/holon-root-ca.crt")

        def fake_exists(path: str) -> bool:
            return path == expected_root_ca

        merge = Recorder.returning("/root/merged.crt")
        monkeypatch.setattr(os.path, "exists", fake_exists)
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888")
        assert env["NODE_EXTRA_CA_CERTS"] == "/root/merged.crt"
        assert merge.calls == [((expected_root_ca,), {})]

    def test_build_proxy_env_missing_ca_warning(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        env = build_proxy_env("http://127.0.0.1:8888", "/nonexistent/ca.pem")
        assert "SSL_CERT_FILE" not in env
        assert "NODE_EXTRA_CA_CERTS" not in env
        assert "GIT_SSL_CAINFO" not in env
        captured = capsys.readouterr()
        assert "Warning: CA certificate not found at '/nonexistent/ca.pem'" in captured.err

    def test_build_proxy_env_holon_ca_cert_env_var(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        ca_cert = tmp_path / "custom-ca.pem"
        ca_cert.write_text("custom cert")
        monkeypatch.setenv("HOLON_CA_CERT", str(ca_cert))

        merge = Recorder.returning("/merged/custom.crt")
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888")
        assert merge.calls == [((str(ca_cert),), {})]
        assert env["NODE_EXTRA_CA_CERTS"] == "/merged/custom.crt"

    def test_no_proxy_aggregates_upper_and_lower_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_PROXY", "internal.corp.com,shared.host")
        monkeypatch.setenv("no_proxy", "local.domain,shared.host")
        env = build_proxy_env("http://127.0.0.1:8888")
        entries = env["NO_PROXY"].split(",")
        assert "internal.corp.com" in entries
        assert "local.domain" in entries
        assert "shared.host" in entries
        assert entries.count("shared.host") == 1
        assert env["no_proxy"] == env["NO_PROXY"]


class TestExecuteInteractiveProcess:
    def test_exit_code_propagation_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        popen = _install_popen(monkeypatch, _FakeProc(Recorder(None, 0), returncode=0))
        code = execute_interactive_process(["test-cmd"], {"ENV": "val"})
        assert code == 0
        call_kwargs = popen.calls[-1][1]
        assert call_kwargs["stdout"] is sys.stdout
        assert call_kwargs["stderr"] is sys.stderr
        assert call_kwargs["env"] == {"ENV": "val"}

    def test_exit_code_propagation_nonzero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_popen(monkeypatch, _FakeProc(Recorder(None, 42), returncode=42))
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 42

    def test_signal_exit_code_propagation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_popen(monkeypatch, _FakeProc(Recorder(None, -signal.SIGINT), returncode=-signal.SIGINT))
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 128 + signal.SIGINT

    def test_execute_interactive_process_os_error_returns_126(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(subprocess, "Popen", Recorder(PermissionError("Permission denied")))
        code = execute_interactive_process(["/usr/local/bin/nonexecutable"], {})
        assert code == 126
        captured = capsys.readouterr()
        assert "Error: Failed to execute '/usr/local/bin/nonexecutable': Permission denied" in captured.err


class TestRunnerRegistrationAndDispatch:
    def test_register_and_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        register(subparsers)

        args = parser.parse_args(["run", "--", "echo", "hello"])
        assert args.command == "run"
        assert args.proxy_url == "http://127.0.0.1:8080"
        assert args.cmd == ["--", "echo", "hello"]
        assert args.handler == handle
        assert args.propagates_exit is True

    def test_handle_run_delegation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        args = argparse.Namespace(cmd=["echo", "hi"], proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")
        execute = Recorder.returning(0)
        monkeypatch.setattr(
            "holon_coherence.commands.runner.build_proxy_env",
            Recorder.returning({"HTTP_PROXY": "http://127.0.0.1:8080"}),
        )
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", execute)
        code = handle(args)
        assert code == 0
        assert len(execute.calls) == 1
        assert execute.calls[0][0][0] == ["echo", "hi"]

    @pytest.mark.parametrize(
        ("cmd", "message"),
        [([], "Error: No command specified to run."), (["--"], "Error: No command specified after '--'.")],
    )
    def test_handle_run_without_command_raises_command_exit(self, cmd: list[str], message: str) -> None:
        args = argparse.Namespace(cmd=cmd, proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")
        with pytest.raises(CommandExit) as exc_info:
            handle(args)
        assert exc_info.value.exit_code == 1
        assert exc_info.value.message == message


class TestProxyEnvironmentInjectionAndMergedCA:
    def test_proxy_routing_variables_injected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)  # why: ambient proxy vars must not leak into exact-match assertions
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(_MERGE, Recorder.returning("/mock/merged.crt"))
        env = build_agent_env("claude", port=9090)
        expected_url = "http://127.0.0.1:9090"
        assert env["HTTP_PROXY"] == expected_url
        assert env["HTTPS_PROXY"] == expected_url
        assert env["ALL_PROXY"] == expected_url
        assert env["http_proxy"] == expected_url
        assert env["https_proxy"] == expected_url
        assert env["all_proxy"] == expected_url
        assert env["NO_PROXY"] == NO_PROXY_HOSTS
        assert env["no_proxy"] == NO_PROXY_HOSTS
        assert env["SSL_CERT_FILE"] == "/mock/merged.crt"
        assert env["REQUESTS_CA_BUNDLE"] == "/mock/merged.crt"
        assert env["CURL_CA_BUNDLE"] == "/mock/merged.crt"
        assert env["NODE_EXTRA_CA_CERTS"] == "/mock/merged.crt"
        assert env["GIT_SSL_CAINFO"] == "/mock/merged.crt"

    def test_proxy_routing_preserves_existing_no_proxy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("NO_PROXY", "internal.corp.com,*.local")
        env = build_agent_env("claude", port=9090)
        assert env["NO_PROXY"] == f"{NO_PROXY_HOSTS},internal.corp.com,*.local"
        assert env["no_proxy"] == f"{NO_PROXY_HOSTS},internal.corp.com,*.local"

    def test_ca_cert_missing_diagnostic_warning(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        env = build_agent_env("claude", port=9090)
        assert "SSL_CERT_FILE" not in env
        assert "REQUESTS_CA_BUNDLE" not in env
        assert "CURL_CA_BUNDLE" not in env
        assert "NODE_EXTRA_CA_CERTS" not in env
        assert "GIT_SSL_CAINFO" not in env
        captured = capsys.readouterr()
        assert "Warning: CA certificate not found" in captured.err
        assert "Ensure 'holon-coherence start' has been run at least once" in captured.err
        assert "initialize CA with 'holon-coherence init-ca'" in captured.err

    def test_inherited_ca_vars_are_cleared_when_bundle_is_missing(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        for var in CA_ENV_VARS:
            monkeypatch.setenv(var, "/nonexistent/stale-bundle.crt")

        with monkeypatch.context() as scoped:
            scoped.setattr(os.path, "exists", Recorder.returning(False))
            env = build_agent_env("claude", port=9090)

        for var in CA_ENV_VARS:
            assert var not in env, f"{var} still points at a bundle that was reported missing"
        assert "Warning: CA certificate not found" in capsys.readouterr().err

    def test_resolved_bundle_overrides_inherited_ca_vars(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        ca = tmp_path / "mitmproxy-ca-cert.pem"
        ca.write_text("-----BEGIN CERTIFICATE-----\n")
        merged = tmp_path / "holon-merged-ca-bundle.crt"
        monkeypatch.setenv("HOLON_CA_CERT", str(ca))
        for var in CA_ENV_VARS:
            monkeypatch.setenv(var, "/nonexistent/stale-bundle.crt")
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)  # why: leaked proxy vars must not skew merged-CA assertions
        monkeypatch.setattr(_MERGE, lambda _p: str(merged))

        env = build_agent_env("claude", port=9090)

        for var in CA_ENV_VARS:
            assert env[var] == str(merged), f"{var} kept the inherited path instead of the resolved bundle"

    def test_build_proxy_env_sets_all_proxy_vars_and_node_extra_ca_certs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)  # why: ambient proxy vars must not leak into exact-match assertions
        monkeypatch.setattr(os.path, "exists", Recorder.returning(True))
        monkeypatch.setattr(_MERGE, Recorder.returning("/path/merged.crt"))
        env = build_proxy_env("http://127.0.0.1:8888")
        assert env["HTTP_PROXY"] == "http://127.0.0.1:8888"
        assert env["HTTPS_PROXY"] == "http://127.0.0.1:8888"
        assert env["ALL_PROXY"] == "http://127.0.0.1:8888"
        assert env["http_proxy"] == "http://127.0.0.1:8888"
        assert env["https_proxy"] == "http://127.0.0.1:8888"
        assert env["all_proxy"] == "http://127.0.0.1:8888"
        assert env["NO_PROXY"] == NO_PROXY_HOSTS
        assert env["no_proxy"] == NO_PROXY_HOSTS
        assert env["SSL_CERT_FILE"] == "/path/merged.crt"
        assert env["REQUESTS_CA_BUNDLE"] == "/path/merged.crt"
        assert env["CURL_CA_BUNDLE"] == "/path/merged.crt"
        assert env["NODE_EXTRA_CA_CERTS"] == "/path/merged.crt"
        assert env["GIT_SSL_CAINFO"] == "/path/merged.crt"

    def test_build_proxy_env_custom_ca_path_and_alt_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_exists(path: str) -> bool:
            return path == "/custom/dir/holon-root-ca.crt"

        merge = Recorder.returning("/alt/merged.crt")
        monkeypatch.setattr(os.path, "exists", fake_exists)
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888", "/custom/dir/mitmproxy-ca-cert.pem")
        assert env["NODE_EXTRA_CA_CERTS"] == "/alt/merged.crt"
        assert merge.calls == [(("/custom/dir/holon-root-ca.crt",), {})]

    def test_build_proxy_env_default_ca_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected_root_ca = os.path.expanduser("~/.holon/certs/holon-root-ca.crt")

        def fake_exists(path: str) -> bool:
            return path == expected_root_ca

        merge = Recorder.returning("/root/merged.crt")
        monkeypatch.setattr(os.path, "exists", fake_exists)
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888")
        assert env["NODE_EXTRA_CA_CERTS"] == "/root/merged.crt"
        assert merge.calls == [((expected_root_ca,), {})]

    def test_build_proxy_env_missing_ca_warning(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(os.path, "exists", Recorder.returning(False))
        env = build_proxy_env("http://127.0.0.1:8888", "/nonexistent/ca.pem")
        assert "SSL_CERT_FILE" not in env
        assert "NODE_EXTRA_CA_CERTS" not in env
        assert "GIT_SSL_CAINFO" not in env
        captured = capsys.readouterr()
        assert "Warning: CA certificate not found at '/nonexistent/ca.pem'" in captured.err

    def test_build_proxy_env_holon_ca_cert_env_var(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        ca_cert = tmp_path / "custom-ca.pem"
        ca_cert.write_text("custom cert")
        monkeypatch.setenv("HOLON_CA_CERT", str(ca_cert))
        monkeypatch.delenv("HOLON_AGENT_KEY", raising=False)

        merge = Recorder.returning("/merged/custom.crt")
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888")
        assert merge.calls == [((str(ca_cert),), {})]
        assert env["NODE_EXTRA_CA_CERTS"] == "/merged/custom.crt"

    def test_build_proxy_env_holon_ca_cert_env_var_not_found_falls_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_CA_CERT", "/nonexistent/env-ca.pem")
        default_ca = os.path.expanduser("~/.holon/proxy-ca/mitmproxy-ca-cert.pem")

        def fake_exists(path: str) -> bool:
            return path == default_ca

        merge = Recorder.returning("/merged/default.crt")
        monkeypatch.setattr(os.path, "exists", fake_exists)
        monkeypatch.setattr(_MERGE, merge)
        env = build_proxy_env("http://127.0.0.1:8888")
        assert merge.calls == [((default_ca,), {})]
        assert env["NODE_EXTRA_CA_CERTS"] == "/merged/default.crt"

    def test_merged_ca_bundle_generation(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text("-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----")

        monkeypatch.setattr(_FIND_SYSTEM_CA, Recorder.returning(str(sys_ca)))
        merged_path = get_or_create_merged_ca_bundle(str(holon_ca))
        assert os.path.isfile(merged_path)
        with open(merged_path, encoding="utf-8") as f:
            content = f.read()
        assert "SYSTEM_ROOT_CA" in content
        assert "HOLON_ROOT_CA" in content

    def test_merged_ca_bundle_relative_path(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text("-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----")

        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(_FIND_SYSTEM_CA, Recorder.returning(str(sys_ca)))
        merged_path = get_or_create_merged_ca_bundle("mitmproxy-ca-cert.pem")
        assert os.path.isabs(merged_path)
        assert os.path.isfile(merged_path)
        assert os.path.basename(merged_path) == "holon-merged-ca-bundle.crt"
        with open(merged_path, encoding="utf-8") as f:
            content = f.read()
        assert "SYSTEM_ROOT_CA" in content
        assert "HOLON_ROOT_CA" in content

    def test_merged_ca_bundle_mtime_caching(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text("-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----")

        merged_path = tmp_path / "holon-merged-ca-bundle.crt"
        merged_path.write_text("CACHED_CONTENT")

        t0 = 1000000.0
        os.utime(holon_ca, (t0, t0))
        os.utime(sys_ca, (t0, t0))
        os.utime(merged_path, (t0 + 100, t0 + 100))

        monkeypatch.setattr(_FIND_SYSTEM_CA, Recorder.returning(str(sys_ca)))
        result = get_or_create_merged_ca_bundle(str(holon_ca))
        assert result == str(merged_path)
        assert merged_path.read_text() == "CACHED_CONTENT"

        os.utime(holon_ca, (t0 + 200, t0 + 200))
        result = get_or_create_merged_ca_bundle(str(holon_ca))
        assert result == str(merged_path)
        content = merged_path.read_text()
        assert "SYSTEM_ROOT_CA" in content
        assert "CACHED_CONTENT" not in content

    def test_find_system_ca_bundle_env_vars(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        cert_file = tmp_path / "custom-cert.pem"
        cert_file.write_text("custom")
        monkeypatch.setenv("SSL_CERT_FILE", str(cert_file))
        assert find_system_ca_bundle() == str(cert_file)

        monkeypatch.delenv("SSL_CERT_FILE", raising=False)
        req_cert = tmp_path / "requests-cert.pem"
        req_cert.write_text("requests")
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(req_cert))
        assert find_system_ca_bundle() == str(req_cert)

        monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        curl_cert = tmp_path / "curl-cert.pem"
        curl_cert.write_text("curl")
        monkeypatch.setenv("CURL_CA_BUNDLE", str(curl_cert))
        assert find_system_ca_bundle() == str(curl_cert)

    def test_find_system_ca_bundle_env_var_returns_abspath(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cert_file = tmp_path / "custom-cert.pem"
        cert_file.write_text("custom")
        monkeypatch.setenv("SSL_CERT_FILE", str(cert_file))
        result = find_system_ca_bundle()
        assert result is not None
        assert os.path.isabs(result), f"Expected abspath, got: {result}"

    def test_find_system_ca_bundle_ssl_paths(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SSL_CERT_FILE", raising=False)
        monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
        ssl_ca = tmp_path / "ssl-ca.pem"
        ssl_ca.write_text("ssl")

        monkeypatch.setattr(ssl, "get_default_verify_paths", Recorder.returning(SimpleNamespace(cafile=str(ssl_ca))))
        assert find_system_ca_bundle() == str(ssl_ca)

    def test_find_system_ca_bundle_ignores_merged_bundle(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        merged_file = tmp_path / "holon-merged-ca-bundle.crt"
        merged_file.write_text("merged")
        real_sys_ca = tmp_path / "sys-ca.crt"
        real_sys_ca.write_text("sys")

        monkeypatch.setenv("SSL_CERT_FILE", str(merged_file))
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(real_sys_ca))
        assert find_system_ca_bundle() == str(real_sys_ca)

    def test_find_system_ca_bundle_ignores_unmerged_holon_certificates(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mitm_ca = tmp_path / "mitmproxy-ca-cert.pem"
        mitm_ca.write_text("mitm")
        root_ca = tmp_path / "holon-root-ca.crt"
        root_ca.write_text("root")
        real_sys_ca = tmp_path / "sys-ca.crt"
        real_sys_ca.write_text("sys")

        monkeypatch.setenv("SSL_CERT_FILE", str(mitm_ca))
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(real_sys_ca))
        assert find_system_ca_bundle() == str(real_sys_ca)

        monkeypatch.setenv("SSL_CERT_FILE", str(root_ca))
        assert find_system_ca_bundle() == str(real_sys_ca)

    def test_find_system_ca_bundle_ssl_paths_ignores_merged_bundle(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("SSL_CERT_FILE", raising=False)
        monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
        merged_file = tmp_path / "holon-merged-ca-bundle.crt"
        merged_file.write_text("merged")
        fallback_ca = tmp_path / "fallback-ca.pem"
        fallback_ca.write_text("fallback")

        monkeypatch.setattr(
            ssl, "get_default_verify_paths", Recorder.returning(SimpleNamespace(cafile=str(merged_file)))
        )
        monkeypatch.setattr("certifi.where", Recorder.returning(str(fallback_ca)))
        assert find_system_ca_bundle() == str(fallback_ca)

    def test_merged_ca_bundle_duplicate_cert_guard(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text(
            "-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----\n\n"
            "-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----"
        )

        monkeypatch.setattr(_FIND_SYSTEM_CA, Recorder.returning(str(sys_ca)))
        merged_path = get_or_create_merged_ca_bundle(str(holon_ca))
        with open(merged_path, encoding="utf-8") as f:
            content = f.read()
        assert content.count("HOLON_ROOT_CA") == 1

    def test_no_proxy_deduplication(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,api.github.com,internal.corp.com,127.0.0.1")
        env = build_agent_env("claude", port=9090)
        entries = env["NO_PROXY"].split(",")
        assert len(entries) == len(set(entries))
        assert "internal.corp.com" in entries
        assert "127.0.0.1" in entries

    def test_no_proxy_aggregates_upper_and_lower_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_PROXY", "internal.corp.com,shared.host")
        monkeypatch.setenv("no_proxy", "local.domain,shared.host")
        env = build_proxy_env("http://127.0.0.1:8888")
        entries = env["NO_PROXY"].split(",")
        assert "internal.corp.com" in entries
        assert "local.domain" in entries
        assert "shared.host" in entries
        assert entries.count("shared.host") == 1
        assert env["no_proxy"] == env["NO_PROXY"]


class TestChildProcessExecutionAndExitCodes:
    def test_exit_code_propagation_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        popen = _install_popen(monkeypatch, _FakeProc(Recorder(None, 0), returncode=0))
        code = execute_interactive_process(["test-cmd"], {"ENV": "val"})
        assert code == 0
        call_kwargs = popen.calls[-1][1]
        assert call_kwargs["stdout"] is sys.stdout
        assert call_kwargs["stderr"] is sys.stderr
        assert call_kwargs["env"] == {"ENV": "val"}

    def test_execute_interactive_process_pseudofile_stdin_uses_pipe(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pseudo_stdin = io.StringIO("fake stdin")
        popen = _install_popen(monkeypatch, _FakeProc(Recorder(None, 0), returncode=0))
        monkeypatch.setattr(sys, "stdin", pseudo_stdin)
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 0
        call_kwargs = popen.calls[-1][1]
        assert call_kwargs["stdin"] is subprocess.PIPE

    def test_exit_code_propagation_nonzero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_popen(monkeypatch, _FakeProc(Recorder(None, 42), returncode=42))
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 42

    def test_signal_exit_code_propagation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_popen(monkeypatch, _FakeProc(Recorder(None, -signal.SIGINT), returncode=-signal.SIGINT))
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 128 + signal.SIGINT

    def test_execute_interactive_process_sigint_suppressed_in_tty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        proc = _FakeProc(Recorder(None, 0), returncode=0)

        signal_calls: list[tuple[int, Any]] = []

        def fake_signal(sig: int, handler: Any) -> Any:
            signal_calls.append((sig, handler))
            return signal.SIG_DFL

        _install_popen(monkeypatch, proc)
        monkeypatch.setattr(sys.stdin, "isatty", Recorder.returning(True))
        monkeypatch.setattr(signal, "signal", fake_signal)
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 0
        assert (signal.SIGINT, signal.SIG_IGN) in signal_calls
        assert proc.sent_signals == []

    def test_execute_interactive_process_sigint_forwarded_when_not_tty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        proc = _FakeProc(Recorder.returning(None), returncode=0)
        _install_forwarding_signal(monkeypatch, proc, signal.SIGINT, isatty=False)
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 0
        assert proc.sent_signals[-1] == signal.SIGINT

    def test_execute_interactive_process_sighup_forwarded_when_available(self, monkeypatch: pytest.MonkeyPatch) -> None:
        if not hasattr(signal, "SIGHUP"):
            pytest.skip("SIGHUP not available on this platform")

        proc = _FakeProc(Recorder.returning(None), returncode=0)
        _install_forwarding_signal(monkeypatch, proc, signal.SIGHUP, isatty=None)
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 0
        assert proc.sent_signals[-1] == signal.SIGHUP

    def test_signal_forwarding_suppresses_lookup_and_os_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        proc = _FakeProc(Recorder.returning(None), returncode=0, send_error=OSError("Process not found"))
        _install_forwarding_signal(monkeypatch, proc, signal.SIGINT, isatty=False)
        code = execute_interactive_process(["test-cmd"], {})
        assert code == 0
        assert proc.sent_signals[-1] == signal.SIGINT

    def test_execute_interactive_process_os_error_returns_126(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(subprocess, "Popen", Recorder(PermissionError("Permission denied")))
        code = execute_interactive_process(["/usr/local/bin/nonexecutable"], {})
        assert code == 126
        captured = capsys.readouterr()
        assert "Error: Failed to execute '/usr/local/bin/nonexecutable': Permission denied" in captured.err


class TestUnverifiedLocalRouteRefusalOnRun:
    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setenv("WIRE_LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setenv("HOLON_CA_CERT", str(tmp_path / "ca" / "ca.pem"))
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )

    @staticmethod
    def _args(cmd: list[str]) -> argparse.Namespace:
        return argparse.Namespace(cmd=cmd, proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")

    @classmethod
    def _run(cls, cmd: list[str], builder: Recorder, execute: Recorder) -> int:
        env_builder: Any = builder
        exec_proc: Any = execute
        return handle_run(cls._args(cmd), env_builder_fn=env_builder, exec_proc_fn=exec_proc)

    @staticmethod
    def _install_cli_spies(monkeypatch: pytest.MonkeyPatch) -> tuple[Recorder, Recorder]:
        builder = Recorder.returning({})
        execute = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.runner.build_proxy_env", builder)
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", execute)
        return builder, execute

    @pytest.mark.parametrize(
        ("cmd", "program_name"),
        [
            (["agy", "-p", "x"], "agy"),
            (["--", "agy"], "agy"),
            (["--", "--", "agy", "-p", "x"], "agy"),
            (["/usr/local/bin/agy"], "agy"),
            (["antigravity"], "antigravity"),
            (["/opt/bin/antigravity", "-p", "x"], "antigravity"),
        ],
    )
    def test_agy_program_with_declared_endpoint_runs_nothing(
        self, cmd: list[str], program_name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        builder = Recorder.returning({})
        execute = Recorder.returning(0)
        with pytest.raises(CommandExit) as exc_info:
            self._run(cmd, builder, execute)
        assert exc_info.value.exit_code == 1
        message = exc_info.value.message or ""
        assert f"cannot pass the launch arguments that keep '{program_name}' on the local model server" in message
        assert "'localhost:8081'" in message
        assert "Nothing was started and nothing was sent" in message
        assert "holon-coherence agy --local-llm-base localhost:8081 --model <id>" in message
        assert builder.calls == []
        assert execute.calls == []

    def test_repeated_separators_exec_the_command_after_them(self) -> None:
        execute = Recorder.returning(4)
        assert self._run(["--", "--", "echo", "hi"], Recorder.returning({}), execute) == 4
        assert execute.calls[0][0][0] == ["echo", "hi"]

    @pytest.mark.parametrize("cmd", [["--"], ["--", "--"]])
    def test_only_separators_report_missing_command(self, cmd: list[str]) -> None:
        with pytest.raises(CommandExit) as exc_info:
            self._run(cmd, Recorder.returning({}), Recorder())
        assert exc_info.value.message == "Error: No command specified after '--'."

    def test_loopback_agy_gateway_warns_once_and_execs_with_value_unchanged(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://127.0.0.1:11434")
        execute = Recorder.returning(3)
        assert self._run(["--", "agy", "-p", "hi"], Recorder.returning({}), execute) == 3
        assert capsys.readouterr().err.count("bypass the holon-coherence proxy on port 8080") == 1
        ((command, env),) = [call[0] for call in execute.calls]
        assert command == ["agy", "-p", "hi"]
        assert env["AGY_LLM_GATEWAY_URL"] == "http://127.0.0.1:11434"

    @pytest.mark.parametrize(
        ("cmd", "gateway_url"),
        [(["agy", "-p", "hi"], "http://127.0.0.1:8080"), (["echo"], "http://127.0.0.1:11434")],
    )
    def test_proxy_port_gateway_or_other_program_does_not_warn(
        self, cmd: list[str], gateway_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", gateway_url)
        assert self._run(cmd, Recorder.returning({}), Recorder.returning(0)) == 0
        assert "bypass" not in capsys.readouterr().err

    def test_ipv6_loopback_on_proxy_port_number_is_not_the_proxy(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://[::1]:8080")
        assert self._run(["agy"], Recorder.returning({}), Recorder.returning(0)) == 0
        assert capsys.readouterr().err.count("bypass the holon-coherence proxy on port 8080") == 1

    def test_declared_endpoint_is_refused_without_bypass_warning(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://127.0.0.1:11434")
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        with pytest.raises(CommandExit):
            self._run(["agy"], Recorder.returning({}), Recorder())
        assert "bypass" not in capsys.readouterr().err

    def test_unparseable_proxy_url_falls_back_to_configured_proxy_port(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("AGY_LLM_GATEWAY_URL", "http://127.0.0.1:9191")
        monkeypatch.setenv("HOLON_PROXY_PORT", "9191")
        args = argparse.Namespace(cmd=["agy"], proxy_url="http://127.0.0.1:notaport", ca_cert="ca.pem")
        env_builder: Any = Recorder.returning({})
        exec_proc: Any = Recorder.returning(0)
        assert handle_run(args, env_builder_fn=env_builder, exec_proc_fn=exec_proc) == 0
        assert "bypass" not in capsys.readouterr().err

    def test_cli_run_agy_with_declared_endpoint_exits_non_zero(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        builder, execute = self._install_cli_spies(monkeypatch)
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "agy"])
        assert exc_info.value.code == 1
        assert "cannot pass the launch arguments that keep 'agy'" in capsys.readouterr().err
        assert builder.calls == []
        assert execute.calls == []

    def test_cli_run_refusal_repeats_no_endpoint_secret(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "http://user:hunter2@localhost:8081/v1?token=tok3n#frag")
        _builder, execute = self._install_cli_spies(monkeypatch)
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "agy"])
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "'http://localhost:8081'" in captured.err
        for secret in ("user", "hunter2", "tok3n", "frag"):
            assert secret not in captured.out + captured.err
        assert execute.calls == []

    @pytest.mark.parametrize(
        ("configured_port", "proxy_flags", "used_port"),
        [
            (None, [], 8080),
            ("9191", [], 9191),
            ("9191", ["--proxy-url", "http://127.0.0.1:7000"], 7000),
        ],
        ids=["default", "configured", "explicit-url"],
    )
    def test_cli_run_uses_one_proxy_port_for_traffic_and_warning(
        self,
        configured_port: str | None,
        proxy_flags: list[str],
        used_port: int,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        if configured_port:
            monkeypatch.setenv("HOLON_PROXY_PORT", configured_port)
        execute = Recorder.returning(0)
        monkeypatch.setattr("holon_coherence.commands.runner.execute_interactive_process", execute)
        for gateway_port in (7000, 8080, 9191):
            monkeypatch.setenv("AGY_LLM_GATEWAY_URL", f"http://127.0.0.1:{gateway_port}")
            with pytest.raises(SystemExit) as exc_info:
                main(["run", *proxy_flags, "agy"])
            assert exc_info.value.code == 0
            warnings = capsys.readouterr().err.count(f"bypass the holon-coherence proxy on port {used_port}")
            assert warnings == (0 if gateway_port == used_port else 1)
        proxy_addresses = [call[0][1]["HTTPS_PROXY"] for call in execute.calls]
        assert proxy_addresses == [f"http://127.0.0.1:{used_port}"] * 3

    def test_run_rejects_local_llm_base_flag_before_running(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        builder, execute = self._install_cli_spies(monkeypatch)
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "--local-llm-base", "localhost:8081", "agy"])
        assert exc_info.value.code not in (0, None)
        capsys.readouterr()
        assert builder.calls == []
        assert execute.calls == []

    def test_local_llm_base_flag_after_the_command_belongs_to_the_command(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, execute = self._install_cli_spies(monkeypatch)
        with pytest.raises(SystemExit) as exc_info:
            main(["run", "mytool", "--local-llm-base", "localhost:8081"])
        assert exc_info.value.code == 0
        assert [call[0][0] for call in execute.calls] == [["mytool", "--local-llm-base", "localhost:8081"]]

    def test_agy_without_declared_endpoint_runs_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        builder = Recorder.returning({})
        execute = Recorder.returning(0)
        assert self._run(["agy", "-p", "x"], builder, execute) == 0
        assert [call[0][0] for call in execute.calls] == [["agy", "-p", "x"]]

    def test_other_program_with_declared_endpoint_runs_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        builder = Recorder.returning({})
        execute = Recorder.returning(0)
        assert self._run(["curl", "-s", "x"], builder, execute) == 0
        assert len(builder.calls) == 1
        assert [call[0][0] for call in execute.calls] == [["curl", "-s", "x"]]


class TestRunNamesItsLocalServer:
    HANDSHAKE = "holon_coherence.commands.local_server_handshake.fetch_capability"

    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.delenv("HOLON_LOCAL_LLM_BASE", raising=False)
        monkeypatch.delenv("HOLON_AGENT_KEY", raising=False)
        for var in ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            monkeypatch.delenv(var, raising=False)

    @staticmethod
    def _run(cmd: list[str], execute: Recorder) -> int:
        args = argparse.Namespace(cmd=cmd, proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")
        exec_proc: Any = execute
        return handle_run(args, env_builder_fn=lambda *_a: {}, exec_proc_fn=exec_proc)

    @pytest.mark.parametrize(
        ("program", "variable", "expected"),
        [
            ("claude", "ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081"),
            ("/usr/bin/codex", "OPENAI_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081/v1"),
            ("opencode", "OPENAI_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081/v1"),
            ("pi", "OPENAI_BASE_URL", "http://127.0.0.1:8080/holon-local/localhost:8081/v1"),
        ],
    )
    @pytest.mark.parametrize(
        "preset", ["", "http://127.0.0.1:8080/holon-local/127.0.0.1:9999"], ids=["clean", "hostile"]
    )
    def test_known_agent_receives_its_named_base_address(
        self, monkeypatch: pytest.MonkeyPatch, program: str, variable: str, expected: str, preset: str
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        if preset:
            monkeypatch.setenv(variable, preset)
        monkeypatch.setattr(self.HANDSHAKE, lambda _port: capability_document())
        execute = Recorder.returning(0)
        assert self._run([program, "-p", "x"], execute) == 0
        (cmd, env), _ = execute.calls[0]
        assert cmd == [program, "-p", "x"]
        assert env[variable] == expected

    def test_other_program_keeps_the_calling_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        monkeypatch.setattr(self.HANDSHAKE, lambda _port: capability_document())
        execute = Recorder.returning(0)
        assert self._run(["curl", "-s", "x"], execute) == 0
        (_, env), _ = execute.calls[0]
        assert env == os.environ.copy()

    @pytest.mark.parametrize("old_answer", [None, {"features": []}, "<html>404</html>"])
    def test_older_proxy_is_refused_and_nothing_runs(self, monkeypatch: pytest.MonkeyPatch, old_answer: object) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        monkeypatch.setattr(self.HANDSHAKE, lambda _port: old_answer)
        monkeypatch.setattr("holon_coherence.commands.local_server_handshake.is_port_in_use", Recorder.returning(True))
        execute = Recorder.returning(0)
        with pytest.raises(CommandExit) as exc_info:
            self._run(["claude", "-p", "x"], execute)
        assert exc_info.value.exit_code == 1
        assert "stop it with `holon-coherence stop`, then run `holon-coherence start --build`" in (
            exc_info.value.message or ""
        )
        assert execute.calls == []

    def test_without_a_local_endpoint_the_proxy_is_not_asked_and_env_is_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        probe = Recorder.returning(None)
        monkeypatch.setattr(self.HANDSHAKE, probe)
        execute = Recorder.returning(0)
        assert self._run(["claude", "-p", "x"], execute) == 0
        (_, env), _ = execute.calls[0]
        assert probe.calls == []
        assert env == os.environ.copy()

    def test_handshake_asks_the_port_of_the_proxy_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:8081")
        probe = Recorder.returning(capability_document())
        monkeypatch.setattr(self.HANDSHAKE, probe)
        args = argparse.Namespace(cmd=["claude"], proxy_url="http://127.0.0.1:9191", ca_cert="ca.pem")
        execute = Recorder.returning(0)
        exec_proc: Any = execute
        assert handle_run(args, env_builder_fn=lambda *_a: {}, exec_proc_fn=exec_proc) == 0
        assert probe.calls == [((9191,), {})]
        (_, env), _ = execute.calls[0]
        assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:9191/holon-local/localhost:8081"


CALLER_ANTHROPIC_KEYS = {"ANTHROPIC_API_KEY": "sk-ant-real", "ANTHROPIC_AUTH_TOKEN": "tok-real"}


class TestCallerAnthropicKeyOnRun:
    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        for var in ("HOLON_LOCAL_LLM_BASE", "HOLON_LOCAL_LLM_ENDPOINT", "HOLON_AGENT_KEY", "HOLON_PROXY_PORT"):
            monkeypatch.delenv(var, raising=False)
        for var, value in CALLER_ANTHROPIC_KEYS.items():
            monkeypatch.setenv(var, value)
        monkeypatch.setattr(
            "holon_coherence.commands.local_server_handshake.fetch_capability", lambda _port: capability_document()
        )

    @staticmethod
    def _child_env(cmd: list[str]) -> dict[str, str]:
        execute = Recorder.returning(0)
        args = argparse.Namespace(cmd=cmd, proxy_url="http://127.0.0.1:8080", ca_cert="ca.pem")
        env_builder: Any = Recorder.returning({})
        exec_proc: Any = execute
        assert handle_run(args, env_builder_fn=env_builder, exec_proc_fn=exec_proc) == 0
        ((_, env), _) = execute.calls[0]
        return env

    @pytest.mark.parametrize(
        ("endpoint", "cmd"),
        [
            (None, ["claude", "-p", "hi"]),
            ("localhost", ["claude", "-p", "hi"]),
            ("localhost:11434", ["python", "x.py"]),
            ("localhost:11434", ["codex", "exec", "hi"]),
            ("localhost:11434", ["opencode"]),
            ("localhost:11434", ["pi"]),
        ],
        ids=["no-endpoint", "portless", "python", "codex", "opencode", "pi"],
    )
    def test_cloud_traffic_keeps_the_callers_key(
        self, monkeypatch: pytest.MonkeyPatch, endpoint: str | None, cmd: list[str]
    ) -> None:
        if endpoint:
            monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", endpoint)
        env = self._child_env(cmd)
        assert {var: env[var] for var in CALLER_ANTHROPIC_KEYS} == CALLER_ANTHROPIC_KEYS
        assert "holon-local" not in env.get("ANTHROPIC_BASE_URL", "")

    @pytest.mark.parametrize("agent_key", [None, "holon-key"])
    def test_named_local_route_never_carries_the_callers_key(
        self, monkeypatch: pytest.MonkeyPatch, agent_key: str | None
    ) -> None:
        monkeypatch.setenv("HOLON_LOCAL_LLM_BASE", "localhost:11434")
        if agent_key:
            monkeypatch.setenv("HOLON_AGENT_KEY", agent_key)
        env = self._child_env(["claude", "-p", "hi"])
        assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080/holon-local/localhost:11434"
        assert env["ANTHROPIC_API_KEY"] == env["ANTHROPIC_AUTH_TOKEN"] == (agent_key or "sk-ant-local")
        assert not {"sk-ant-real", "tok-real"} & set(env.values())
