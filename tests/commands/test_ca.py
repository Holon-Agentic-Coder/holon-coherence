from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from holon_coherence.ca_generator import _sync_mitmproxy_ca
from holon_coherence.commands.ca import (
    find_system_ca_bundle,
    get_or_create_merged_ca_bundle,
    handle,
    register,
)
from holon_coherence.settings import CoherenceSettings
from tests.recorder import Recorder


class TestFindSystemCABundle:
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

        mock_paths = SimpleNamespace(cafile=str(ssl_ca))
        monkeypatch.setattr("ssl.get_default_verify_paths", lambda: mock_paths)
        assert find_system_ca_bundle() == str(ssl_ca)

    def test_find_system_ca_bundle_uses_explicit_settings(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cert = tmp_path / "curl-cert.pem"
        cert.write_text("curl")
        explicit = CoherenceSettings(curl_ca_bundle=str(cert))
        from_env = Recorder(explicit)
        monkeypatch.setattr("holon_coherence.commands.ca.CoherenceSettings.from_env", from_env)
        assert find_system_ca_bundle() == str(cert)
        assert from_env.calls == [((), {})]

    def test_find_system_ca_bundle_env_var_precedence(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        certs = {}
        for env_var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
            certs[env_var] = tmp_path / f"{env_var.lower()}.pem"
            certs[env_var].write_text(env_var)
            monkeypatch.setenv(env_var, str(certs[env_var]))
        assert find_system_ca_bundle() == str(certs["SSL_CERT_FILE"])

        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing.pem"))
        assert find_system_ca_bundle() == str(certs["REQUESTS_CA_BUNDLE"])

    def test_find_system_ca_bundle_trims_padded_env_value(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cert = tmp_path / "padded-cert.pem"
        cert.write_text("padded")
        monkeypatch.setenv("SSL_CERT_FILE", f"  {cert}  ")
        assert find_system_ca_bundle() == str(cert)

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_find_system_ca_bundle_skips_blank_env_values(
        self, blank: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for env_var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
            monkeypatch.setenv(env_var, blank)
        ssl_ca = tmp_path / "ssl-ca.pem"
        ssl_ca.write_text("ssl")
        monkeypatch.setattr("ssl.get_default_verify_paths", lambda: SimpleNamespace(cafile=str(ssl_ca)))
        assert find_system_ca_bundle() == str(ssl_ca)

    def test_find_system_ca_bundle_ignores_merged_bundle(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        merged_file = tmp_path / "holon-merged-ca-bundle.crt"
        merged_file.write_text("merged")
        real_sys_ca = tmp_path / "sys-ca.crt"
        real_sys_ca.write_text("sys")
        monkeypatch.setenv("SSL_CERT_FILE", str(merged_file))
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(real_sys_ca))
        assert find_system_ca_bundle() == str(real_sys_ca)

    def test_find_system_ca_bundle_logs_debug_on_ssl_verify_paths_error(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        monkeypatch.delenv("SSL_CERT_FILE", raising=False)
        monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
        fallback_ca = tmp_path / "fallback-ca.crt"
        fallback_ca.write_text("fallback")

        def broken_verify_paths() -> object:
            raise OSError("ssl paths unavailable")

        monkeypatch.setattr("ssl.get_default_verify_paths", broken_verify_paths)
        monkeypatch.setitem(sys.modules, "certifi", None)
        monkeypatch.setattr("holon_coherence.commands.ca.SYSTEM_CA_BUNDLE_CANDIDATE_PATHS", (str(fallback_ca),))
        with caplog.at_level(logging.DEBUG, logger="holon_coherence.commands.ca"):
            result = find_system_ca_bundle()

        assert result == str(fallback_ca)
        debug_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.DEBUG]
        assert any("ssl paths unavailable" in msg for msg in debug_msgs)


class TestGetOrCreateMergedCABundle:
    def test_merged_ca_bundle_generation(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text("-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----")

        monkeypatch.setattr("holon_coherence.commands.ca.find_system_ca_bundle", lambda: str(sys_ca))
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
        monkeypatch.setattr("holon_coherence.commands.ca.find_system_ca_bundle", lambda: str(sys_ca))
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

        monkeypatch.setattr("holon_coherence.commands.ca.find_system_ca_bundle", lambda: str(sys_ca))
        result = get_or_create_merged_ca_bundle(str(holon_ca))
        assert result == str(merged_path)
        assert merged_path.read_text() == "CACHED_CONTENT"

        os.utime(holon_ca, (t0 + 200, t0 + 200))
        monkeypatch.setattr("holon_coherence.commands.ca.find_system_ca_bundle", lambda: str(sys_ca))
        result = get_or_create_merged_ca_bundle(str(holon_ca))
        assert result == str(merged_path)
        content = merged_path.read_text()
        assert "SYSTEM_ROOT_CA" in content
        assert "CACHED_CONTENT" not in content

    def test_merged_ca_bundle_deduplication(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        holon_ca = tmp_path / "mitmproxy-ca-cert.pem"
        holon_ca.write_text("-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----")

        sys_ca = tmp_path / "system-ca.pem"
        sys_ca.write_text(
            "-----BEGIN CERTIFICATE-----\nSYSTEM_ROOT_CA\n-----END CERTIFICATE-----\n"
            "-----BEGIN CERTIFICATE-----\nHOLON_ROOT_CA\n-----END CERTIFICATE-----"
        )

        monkeypatch.setattr("holon_coherence.commands.ca.find_system_ca_bundle", lambda: str(sys_ca))
        merged_path = get_or_create_merged_ca_bundle(str(holon_ca))
        with open(merged_path, encoding="utf-8") as f:
            content = f.read()
        assert content.count("HOLON_ROOT_CA") == 1


class TestCACommandRegistrationAndDispatch:
    def test_register_and_defaults(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        register(subparsers)

        args = parser.parse_args(["init-ca"])
        assert args.command == "init-ca"
        assert args.output_dir == os.path.expanduser("~/.holon/proxy-ca")
        assert args.handler == handle
        assert getattr(args, "propagates_exit", False) is False

    def test_handle_init_ca_invoked(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        out_dir = tmp_path / "ca"
        args = argparse.Namespace(output_dir=str(out_dir))
        monkeypatch.setattr("holon_coherence.commands.ca.generate_root_ca", lambda *a, **k: ("/cert.pem", "/key.pem"))
        res = handle(args)
        assert res == 0


class TestSyncMitmproxyCALogging:
    def test_sync_mitmproxy_ca_logs_warning_on_cert_copy_oserror(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ca_cert = tmp_path / "holon-root-ca.crt"
        ca_key = tmp_path / "holon-root-ca.key"
        ca_cert.write_text("-----BEGIN CERTIFICATE-----\nCERT\n-----END CERTIFICATE-----\n", encoding="utf-8")
        ca_key.write_text("-----BEGIN PRIVATE KEY-----\nKEY\n-----END PRIVATE KEY-----\n", encoding="utf-8")

        def denied(*args: object, **kwargs: object) -> object:
            raise PermissionError("read-only cert target")

        with (
            monkeypatch.context() as m,
            caplog.at_level(logging.WARNING, logger="holon_coherence.ca_generator"),
        ):
            m.setattr("holon_coherence.ca_generator.shutil.copyfile", denied)
            _sync_mitmproxy_ca(str(ca_cert), str(ca_key), str(tmp_path))

        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert any("mitmproxy-ca-cert.pem" in msg and "read-only cert target" in msg for msg in warnings)
        assert (tmp_path / "mitmproxy-ca.pem").is_file()

    def test_sync_mitmproxy_ca_logs_warning_on_bundle_write_oserror(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ca_cert = tmp_path / "holon-root-ca.crt"
        ca_key = tmp_path / "holon-root-ca.key"
        ca_cert.write_text("-----BEGIN CERTIFICATE-----\nCERT\n-----END CERTIFICATE-----\n", encoding="utf-8")
        ca_key.write_text("-----BEGIN PRIVATE KEY-----\nKEY\n-----END PRIVATE KEY-----\n", encoding="utf-8")

        def denied(*args: object, **kwargs: object) -> object:
            raise PermissionError("read-only bundle target")

        with (
            monkeypatch.context() as m,
            caplog.at_level(logging.WARNING, logger="holon_coherence.ca_generator"),
        ):
            m.setattr("holon_coherence.ca_generator.os.open", denied)
            _sync_mitmproxy_ca(str(ca_cert), str(ca_key), str(tmp_path))

        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert any("mitmproxy-ca.pem" in msg and "read-only bundle target" in msg for msg in warnings)
        assert (tmp_path / "mitmproxy-ca-cert.pem").is_file()
