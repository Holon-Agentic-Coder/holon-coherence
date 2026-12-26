from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import holon_coherence.settings as settings_mod
from holon_coherence.host_local import (
    GATEWAY_HOSTNAME,
    HOST_LOCAL_ENV_VAR,
    LocalTarget,
    _parse_url,
    decide_rewrite,
    decode_declared_servers,
    decode_targets,
    detect_host_addresses,
    encode_declared_servers,
    encode_targets,
    expand_equivalence_class,
    is_loopback_host,
    normalize_host,
    parse_local_target,
    parse_no_proxy,
    plan_no_proxy_pruning,
    rewrite_connection,
    targets_from_env,
)

GATEWAY = "192.168.65.254"
HOST_IPS = ("192.168.2.13", "10.0.0.7")
DEFAULT_NO_PROXY = "localhost,127.0.0.1,::1,169.254.169.254,api.github.com,github.com"


class TestParseLocalTarget:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("localhost:8081", LocalTarget("localhost", 8081)),
            ("127.0.0.1:8081", LocalTarget("127.0.0.1", 8081)),
            ("192.168.2.13:8081", LocalTarget("192.168.2.13", 8081)),
            ("[::1]:8081", LocalTarget("::1", 8081)),
            ("LOCALHOST:8081", LocalTarget("localhost", 8081)),
            ("  localhost:8081  ", LocalTarget("localhost", 8081)),
            ("localhost", LocalTarget("localhost", None)),
            ("ollama.local", LocalTarget("ollama.local", None)),
            ("fe80::1", LocalTarget("fe80::1", None)),
            ("[::1]", LocalTarget("::1", None)),
            ("[fe80::1%en0]:9", LocalTarget("fe80::1", 9)),
            ("localhost:1", LocalTarget("localhost", 1)),
            ("localhost:65535", LocalTarget("localhost", 65535)),
        ],
    )
    def test_authority_forms(self, raw: str, expected: LocalTarget) -> None:
        assert parse_local_target(raw) == expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("http://localhost:8081/v1", LocalTarget("localhost", 8081)),
            ("http://localhost:8081", LocalTarget("localhost", 8081)),
            ("http://localhost:8081/v1/chat/completions", LocalTarget("localhost", 8081)),
            ("http://localhost:8081/v1?key=abc", LocalTarget("localhost", 8081)),
            ("http://127.0.0.1:11434/v1/", LocalTarget("127.0.0.1", 11434)),
            ("https://lmstudio.local:1234/v1", LocalTarget("lmstudio.local", 1234)),
            ("http://localhost/v1", LocalTarget("localhost", 80)),
            ("https://localhost/v1", LocalTarget("localhost", 443)),
            ("http://localhost", LocalTarget("localhost", 80)),
            ("https://localhost", LocalTarget("localhost", 443)),
        ],
    )
    def test_base_url_forms(self, raw: str, expected: LocalTarget) -> None:
        assert parse_local_target(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            None,
            "",
            "   ",
            "localhost:abc",
            "localhost:",
            "127.0.0.1:",
            "[::1]:",
            "localhost:0",
            "localhost:99999",
            "://x",
            "0.0.0.0:8081",
            "::",
            "[::]:80",
            ":::11434",
            "[::1",
            "[::1]x",
            "[]:80",
            "localhost:65536",
            "host:notaport",
            "a:b:c",
        ],
    )
    def test_invalid_forms(self, raw: str | None) -> None:
        assert parse_local_target(raw) is None

    def test_normalize_host_strips_brackets_zone_and_dot(self) -> None:
        assert normalize_host("[fe80::1%en0]") == "fe80::1"
        assert normalize_host("Localhost.") == "localhost"

    def test_is_loopback_host_covers_ranges_and_names(self) -> None:
        assert is_loopback_host("localhost")
        assert is_loopback_host("model.localhost")
        assert is_loopback_host("api.localhost")
        assert is_loopback_host("sub.domain.localhost")
        assert is_loopback_host("127.0.0.1")
        assert is_loopback_host("127.0.0.53")
        assert is_loopback_host("::1")
        assert not is_loopback_host("192.168.2.13")
        assert not is_loopback_host("169.254.169.254")
        assert not is_loopback_host("api.anthropic.com")
        assert not is_loopback_host("notlocalhost")
        assert not is_loopback_host("localhost.example.com")

    @pytest.mark.parametrize(
        "raw",
        ["localhost:²", "localhost:" + "9" * 5000, "localhost:١١٤٣٤", "[::1]:١١٤٣٤", "[::1]:²", "localhost:123456"],
        ids=[
            "superscript",
            "5000-digits",
            "arabic-indic",
            "bracketed-arabic-indic",
            "bracketed-superscript",
            "6-digits",
        ],
    )
    def test_garbled_port_is_rejected_without_raising(self, raw: str) -> None:
        assert parse_local_target(raw) is None

    def test_parse_url_alias(self) -> None:
        assert _parse_url("http://localhost/v1") == LocalTarget("localhost", 80)
        assert _parse_url("https://localhost/v1") == LocalTarget("localhost", 443)


class TestEquivalenceClass:
    def test_loopback_declaration_expands_to_every_host_literal(self) -> None:
        targets = expand_equivalence_class(LocalTarget("localhost", 8081), HOST_IPS)
        hosts = {target.host for target in targets}
        assert hosts == {"localhost", "127.0.0.1", "::1", *HOST_IPS}
        assert {target.port for target in targets} == {8081}

    def test_host_ip_declaration_does_not_grab_loopback(self) -> None:
        targets = expand_equivalence_class(LocalTarget("192.168.2.13", 8081), HOST_IPS)
        hosts = {target.host for target in targets}
        assert "192.168.2.13" in hosts
        assert "localhost" not in hosts
        assert "127.0.0.1" not in hosts

    def test_remote_peer_is_left_alone(self) -> None:
        assert expand_equivalence_class(LocalTarget("10.20.30.40", 8000), HOST_IPS) == (
            LocalTarget("10.20.30.40", 8000),
        )

    def test_gateway_name_never_needs_rewriting(self) -> None:
        targets = expand_equivalence_class(LocalTarget("localhost", 11434), (GATEWAY_HOSTNAME,))
        assert GATEWAY_HOSTNAME not in {target.host for target in targets}

    def test_gateway_name_preserved_when_explicitly_declared(self) -> None:
        targets = expand_equivalence_class(LocalTarget(GATEWAY_HOSTNAME, 8081))
        assert targets == (LocalTarget(GATEWAY_HOSTNAME, 8081),)

    def test_encode_decode_round_trip(self) -> None:
        targets = expand_equivalence_class(LocalTarget("localhost", 8081), HOST_IPS)
        encoded = encode_targets(targets)
        assert decode_targets(encoded) == targets
        assert "8081" in encoded

    def test_decode_drops_junk_and_dedupes(self) -> None:
        assert decode_targets("localhost:8081, localhost:8081, ::,  bad:port ") == (LocalTarget("localhost", 8081),)
        assert decode_targets(None) == ()
        assert decode_targets("") == ()

    def test_targets_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "localhost:11434,127.0.0.1:11434")
        assert targets_from_env() == (LocalTarget("localhost", 11434), LocalTarget("127.0.0.1", 11434))
        assert targets_from_env({}) == ()

    def test_targets_from_env_trims_process_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, " localhost:11434 ")
        assert targets_from_env() == (LocalTarget("localhost", 11434),)

    def test_targets_from_env_injected_mapping_wins(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, "localhost:11434")
        assert targets_from_env({HOST_LOCAL_ENV_VAR: "127.0.0.1:8081"}) == (LocalTarget("127.0.0.1", 8081),)

    def test_targets_from_env_blank_or_unset_is_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert targets_from_env({HOST_LOCAL_ENV_VAR: "  "}) == ()
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        assert targets_from_env() == ()


class TestRewriteDecision:
    TARGETS = decode_targets("localhost:8081,127.0.0.1:8081,[::1]:8081,192.168.2.13:8081")

    def test_loopback_is_rewritten_only_on_declared_ports(self) -> None:
        for host in ("localhost", "127.0.0.1", "::1"):
            decision = decide_rewrite(host, 8081, self.TARGETS, GATEWAY)
            assert decision.should_rewrite
            assert decision.address == (GATEWAY, 8081)
            assert decision.reason == "loopback"
        undeclared = decide_rewrite("127.0.0.1", 3000, self.TARGETS, GATEWAY)
        assert not undeclared.should_rewrite
        assert undeclared.reason == "not-allow-listed"

    def test_port_is_preserved(self) -> None:
        targets = decode_targets("localhost:11434")
        assert decide_rewrite("localhost", 11434, targets, GATEWAY).address == (GATEWAY, 11434)

    def test_allow_listed_host_ip_is_rewritten(self) -> None:
        decision = decide_rewrite("192.168.2.13", 8081, self.TARGETS, GATEWAY)
        assert decision.should_rewrite
        assert decision.reason == "allow-listed"

    def test_allow_listed_host_on_other_port_is_not_rewritten(self) -> None:
        assert decide_rewrite("192.168.2.13", 9999, self.TARGETS, GATEWAY).address is None

    # why: an undeclared LAN host may be a real remote inference box
    def test_genuine_lan_peer_is_never_rewritten(self) -> None:
        decision = decide_rewrite("192.168.2.99", 8081, self.TARGETS, GATEWAY)
        assert decision.address is None
        assert decision.reason == "not-allow-listed"

    def test_public_host_is_never_rewritten(self) -> None:
        for host in ("api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com"):
            assert decide_rewrite(host, 443, self.TARGETS, GATEWAY).address is None

    def test_link_local_metadata_is_not_rewritten(self) -> None:
        assert decide_rewrite("169.254.169.254", 80, self.TARGETS, GATEWAY).address is None

    def test_without_declaration_the_addon_is_inert(self) -> None:
        decision = decide_rewrite("localhost", 8081, (), GATEWAY)
        assert decision.address is None
        assert decision.reason == "not-configured"

    def test_gateway_already_correct(self) -> None:
        assert decide_rewrite(GATEWAY_HOSTNAME, 8081, self.TARGETS, GATEWAY).reason == "already-gateway"

    # why: rewriting the proxy's own published port would dial back into itself
    def test_proxy_own_port_never_loops(self) -> None:
        decision = decide_rewrite("localhost", 8080, self.TARGETS, GATEWAY, proxy_ports=(8080,))
        assert decision.address is None
        assert decision.reason == "proxy-own-port"

    def test_gateway_unresolved_reports_actionable_reason(self) -> None:
        decision = decide_rewrite("localhost", 8081, self.TARGETS, None)
        assert decision.address is None
        assert decision.reason == "gateway-unresolved"

    def test_missing_authority(self) -> None:
        assert decide_rewrite(None, 8081, self.TARGETS, GATEWAY).reason == "no-authority"
        assert decide_rewrite("localhost", None, self.TARGETS, GATEWAY).reason == "no-authority"

    def test_portless_target_matches_only_default_port_80(self) -> None:
        targets = decode_targets("192.168.2.13")
        assert decide_rewrite("192.168.2.13", 80, targets, GATEWAY).should_rewrite
        assert not decide_rewrite("192.168.2.13", 1234, targets, GATEWAY).should_rewrite
        loopback_targets = decode_targets("localhost")
        assert decide_rewrite("localhost", 80, loopback_targets, GATEWAY).should_rewrite
        assert not decide_rewrite("localhost", 9999, loopback_targets, GATEWAY).should_rewrite

    def test_loopback_not_rewritten_when_only_lan_targets_configured(self) -> None:
        targets = decode_targets("192.168.2.13:8081")
        decision = decide_rewrite("localhost", 8081, targets, GATEWAY)
        assert decision.address is None
        assert decision.reason == "not-allow-listed"

    def test_loopback_rewritten_when_port_declared_via_gateway_spelling(self) -> None:
        targets = decode_targets(f"devbox:8081,{GATEWAY_HOSTNAME}:8081")
        for host in ("localhost", "127.0.0.1", "::1"):
            decision = decide_rewrite(host, 8081, targets, GATEWAY)
            assert decision.should_rewrite
            assert decision.address == (GATEWAY, 8081)
            assert decision.reason == "loopback"
        other_port = decide_rewrite("localhost", 9999, targets, GATEWAY)
        assert other_port.address is None
        assert other_port.reason == "not-allow-listed"


class _FakeServer:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.address = address


class _FakeHookData:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.server = _FakeServer(address)


class TestRewriteConnection:
    TARGETS = decode_targets("localhost:8081,127.0.0.1:8081,192.168.2.13:8081")

    def test_mutates_address(self) -> None:
        data: Any = _FakeHookData(("localhost", 8081))
        decision = rewrite_connection(data, self.TARGETS, GATEWAY)
        assert decision.should_rewrite
        assert data.server.address == (GATEWAY, 8081)

    def test_leaves_untouched_when_not_applicable(self) -> None:
        data: Any = _FakeHookData(("api.openai.com", 443))
        assert not rewrite_connection(data, self.TARGETS, GATEWAY).should_rewrite
        assert data.server.address == ("api.openai.com", 443)

    def test_survives_missing_server(self) -> None:
        class _NoServer:
            pass

        assert rewrite_connection(_NoServer(), self.TARGETS, GATEWAY).reason == "no-authority"


class TestNoProxyPruning:
    # why: a loopback entry left in NO_PROXY means the agent never asks the proxy at all
    def test_loopback_declaration_removes_the_whole_loopback_class(self) -> None:
        plan = plan_no_proxy_pruning(DEFAULT_NO_PROXY, LocalTarget("localhost", 8081))
        assert set(plan.remove) == {"localhost", "127.0.0.1", "::1"}
        assert set(plan.keep) == {"169.254.169.254", "api.github.com", "github.com"}
        assert plan.intercepted

    def test_host_ip_declaration_leaves_loopback_bypass_intact(self) -> None:
        plan = plan_no_proxy_pruning(DEFAULT_NO_PROXY, LocalTarget("192.168.2.13", 8081), HOST_IPS)
        assert plan.remove == ()
        assert "localhost" in plan.keep

    def test_port_scoped_entry_removes_only_that_port(self) -> None:
        value = "localhost:8081,localhost:3000,github.com"
        plan = plan_no_proxy_pruning(value, LocalTarget("localhost", 8081))
        assert plan.remove == ("localhost:8081",)
        assert "localhost:3000" in plan.keep

    def test_wildcard_is_reported_not_removed(self) -> None:
        plan = plan_no_proxy_pruning("*,github.com", LocalTarget("localhost", 8081))
        assert plan.blocked_by_wildcard
        assert "*" in plan.keep
        assert not plan.intercepted

    def test_suffix_entry_is_matched(self) -> None:
        plan = plan_no_proxy_pruning(".localhost,github.com", LocalTarget("localhost", 8081))
        assert plan.remove == (".localhost",)

    def test_wildcard_subdomain_entry_is_matched(self) -> None:
        plan = plan_no_proxy_pruning("*.localhost,github.com", LocalTarget("localhost", 8081))
        assert plan.remove == ("*.localhost",)

    def test_no_target_in_value_is_a_no_op(self) -> None:
        plan = plan_no_proxy_pruning("api.github.com,github.com", LocalTarget("localhost", 8081))
        assert plan.remove == ()
        assert not plan.intercepted

    def test_empty_value(self) -> None:
        assert plan_no_proxy_pruning(None, LocalTarget("localhost", 8081)).keep == ()

    def test_parse_no_proxy_dedupes_and_strips(self) -> None:
        assert parse_no_proxy(" localhost , 127.0.0.1 ,, localhost ") == ("localhost", "127.0.0.1")
        assert parse_no_proxy(None) == ()


class _FakeServerConn:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.address = address
        self.error: str | None = None


class _FakeConnectData:
    def __init__(self, address: tuple[str, int] | None) -> None:
        self.server = _FakeServerConn(address)
        self.hook = None


class TestMitmproxyServerConnectHook:
    ALLOW_LIST = "127.0.0.1:8081,192.168.2.13:8081,localhost:8081"

    def _addon(self) -> Any:
        from holon_coherence.proxy.addon import MitmproxyAddon

        return MitmproxyAddon(cache_dir="/tmp/holon-test-cache")

    def test_host_mode_is_left_untouched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: False)
        data: Any = _FakeConnectData(("localhost", 8081))
        self._addon().server_connect(data)
        # why: on the host localhost genuinely is the target, so rewriting there would be wrong
        assert data.server.address == ("localhost", 8081)

    def test_without_allow_list_the_hook_is_inert(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(HOST_LOCAL_ENV_VAR, raising=False)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        data: Any = _FakeConnectData(("localhost", 8081))
        self._addon().server_connect(data)
        assert data.server.address == ("localhost", 8081)

    def test_container_rewrites_and_logs_original_authority(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY)
        logged: list[str] = []
        monkeypatch.setattr("holon_coherence.proxy.addon.log_telemetry", logged.append)

        data: Any = _FakeConnectData(("localhost", 8081))
        self._addon().server_connect(data)

        assert data.server.address == (GATEWAY, 8081)
        assert logged and "localhost:8081" in logged[0] and GATEWAY in logged[0]

    # why: 8081 is a common model-server port, so assuming the proxy owns it would block it
    def test_only_the_listen_port_counts_as_self(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY)
        addon = self._addon()
        assert addon._proxy_own_ports() == (8080,)
        data: Any = _FakeConnectData(("localhost", 8081))
        addon.server_connect(data)
        assert data.server.address == (GATEWAY, 8081)

    def test_public_hosts_are_never_rewritten(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY)
        for host, port, expected_host in (
            ("api.anthropic.com", 443, "160.79.104.10"),
            ("192.168.2.99", 8081, "192.168.2.99"),
            ("169.254.169.254", 80, "169.254.169.254"),
        ):
            addon = self._addon()
            addon._host_addresses_fn = lambda: ()
            addon._resolve_host = lambda _h, _p: ("160.79.104.10",)
            data: Any = _FakeConnectData((host, port))
            addon.server_connect(data)
            assert data.server.address == (expected_host, port)
            assert data.server.error is None

    def test_gateway_failure_warns_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: None)
        logged: list[str] = []
        monkeypatch.setattr("holon_coherence.proxy.addon.log_telemetry", logged.append)

        addon = self._addon()
        for _ in range(3):
            data: Any = _FakeConnectData(("localhost", 8081))
            addon.server_connect(data)
            assert data.server.address == ("localhost", 8081)

        warnings = [entry for entry in logged if "WARNING" in entry]
        assert len(warnings) == 1
        assert "host-gateway" in warnings[0]

    def test_gateway_resolution_retries_on_failure_and_caches_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        calls: list[str | None] = [None, None, GATEWAY]

        def _mock_resolve() -> str | None:
            if calls:
                return calls.pop(0)
            return GATEWAY

        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", _mock_resolve)
        addon = self._addon()
        assert addon._resolve_gateway() is None
        assert addon._resolve_gateway() is None
        assert addon._resolve_gateway() == GATEWAY
        assert addon._resolve_gateway() == GATEWAY
        assert len(calls) == 0

    def test_proxy_own_port_connection_blocked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(HOST_LOCAL_ENV_VAR, self.ALLOW_LIST)
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setattr("holon_coherence.proxy.addon.resolve_gateway_address", lambda: GATEWAY)
        addon = self._addon()
        data: Any = _FakeConnectData(("localhost", 8080))
        addon.server_connect(data)
        assert data.server.address == ("localhost", 8080)
        assert data.server.error == "Connection to proxy's own port blocked"

    def test_proxy_own_port_from_env_avoids_loop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOLON_PROXY_PORT", "9090")
        addon = self._addon()
        ports = addon._proxy_own_ports()
        assert 9090 in ports

    # why: in container mode only HOLON_PROXY_PORT is a self-loop hazard
    def test_proxy_own_port_in_container_does_not_treat_listen_port_as_published(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.setenv("HOLON_PROXY_PORT", "9090")
        addon = self._addon()
        assert addon._proxy_own_ports() == (9090,)

    def test_proxy_own_port_in_container_defaults_to_8080(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("holon_coherence.proxy.addon.in_container", lambda: True)
        monkeypatch.delenv("HOLON_PROXY_PORT", raising=False)
        addon = self._addon()
        assert addon._proxy_own_ports() == (8080,)


class TestDetectHostAddresses:
    def test_udp_probe_address_prioritized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _FakeSocket:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def connect(self, endpoint: Any) -> None:
                pass

            def getsockname(self) -> tuple[str, int]:
                return ("192.168.1.50", 54321)

            def __enter__(self) -> _FakeSocket:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        monkeypatch.setattr("socket.socket", _FakeSocket)

        def _mock_getaddrinfo(*args: Any, **kwargs: Any) -> list[Any]:
            pytest.fail("getaddrinfo should not be called when UDP probe succeeds")

        monkeypatch.setattr("socket.getaddrinfo", _mock_getaddrinfo)
        assert detect_host_addresses() == ("192.168.1.50",)

    def test_docker_bridge_and_cgnat_filtered_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _FailingSocket:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def connect(self, endpoint: Any) -> None:
                raise OSError("unreachable")

            def __enter__(self) -> _FailingSocket:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        monkeypatch.setattr("socket.socket", _FailingSocket)
        loopback_ip = "127.0.0.1"
        # why: the docker0 bridge and Tailscale (RFC 6598) ranges are not reachable LAN addresses and must be excluded
        docker_bridge_ip = "172.17.0.1"
        cgnat_tailscale_ip = "100.64.1.2"
        valid_lan_ip = "192.168.1.100"
        fake_addrinfo = [
            (2, 1, 6, "", (loopback_ip, 0)),
            (2, 1, 6, "", (docker_bridge_ip, 0)),
            (2, 1, 6, "", (cgnat_tailscale_ip, 0)),
            (2, 1, 6, "", (valid_lan_ip, 0)),
        ]
        monkeypatch.setattr("socket.getaddrinfo", lambda *args, **kwargs: fake_addrinfo)
        assert detect_host_addresses() == (valid_lan_ip,)


class TestInContainer:
    def test_in_container_follows_marker_and_env_flag(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        marker = tmp_path / ".dockerenv"
        monkeypatch.setattr("holon_coherence.settings.DOCKERENV_PATH", str(marker))
        monkeypatch.setenv("HOLON_IN_CONTAINER", "1")
        assert settings_mod.in_container() is True
        monkeypatch.delenv("HOLON_IN_CONTAINER")
        assert settings_mod.in_container() is False
        marker.touch()
        assert settings_mod.in_container() is True


OLLAMA = (LocalTarget("localhost", 11434), LocalTarget("127.0.0.1", 11434), LocalTarget("::1", 11434))
LAN_SERVER = (LocalTarget("10.0.0.7", 8080),)


class TestDeclaredServers:
    @pytest.mark.parametrize("servers", [(OLLAMA, LAN_SERVER), (LAN_SERVER, OLLAMA)])
    def test_round_trip_keeps_each_declaration_and_its_order(
        self, servers: tuple[tuple[LocalTarget, ...], ...]
    ) -> None:
        assert decode_declared_servers(encode_declared_servers(servers)) == servers

    def test_every_declaration_ends_with_the_terminator(self) -> None:
        assert encode_declared_servers((LAN_SERVER,)) == "10.0.0.7:8080;"
        assert (
            encode_declared_servers((OLLAMA, LAN_SERVER))
            == "localhost:11434,127.0.0.1:11434,[::1]:11434;10.0.0.7:8080;"
        )

    def test_declared_spelling_stays_first(self) -> None:
        declared = (LocalTarget("::1", 11434), LocalTarget("127.0.0.1", 11434), LocalTarget("localhost", 11434))
        assert decode_declared_servers(encode_declared_servers((declared,)))[0][0] == LocalTarget("::1", 11434)

    def test_repeated_declaration_is_written_once(self) -> None:
        assert decode_declared_servers(encode_declared_servers((OLLAMA, LAN_SERVER, OLLAMA))) == (OLLAMA, LAN_SERVER)

    def test_overlapping_declarations_merge_into_the_first_server(self) -> None:
        moved = (LocalTarget("localhost", 11434), LocalTarget("192.168.2.99", 11434))
        assert decode_declared_servers(encode_declared_servers((OLLAMA, LAN_SERVER, moved))) == (
            (*OLLAMA, LocalTarget("192.168.2.99", 11434)),
            LAN_SERVER,
        )

    def test_flat_readers_see_the_union_of_a_grouped_spec(self) -> None:
        spec = encode_declared_servers((OLLAMA, LAN_SERVER))
        assert decode_targets(spec) == (*OLLAMA, *LAN_SERVER)

    def test_same_port_declarations_stay_separate(self) -> None:
        servers = ((LocalTarget("localhost", 8080),), (LocalTarget("10.0.0.7", 8080),))
        assert decode_declared_servers("localhost:8080;10.0.0.7:8080;") == servers
        assert decode_declared_servers(encode_declared_servers(servers)) == servers

    def test_empty_spec_declares_nothing(self) -> None:
        assert decode_declared_servers(None) == ()
        assert decode_declared_servers("") == ()
        assert decode_declared_servers(";;") == ()

    @pytest.mark.parametrize("order", ["loopback-first", "hostname-first"])
    def test_localhost_and_own_hostname_carrying_gateway_merge_into_one_server(self, order: str) -> None:
        own_name = (LocalTarget("devbox", 11434), LocalTarget(GATEWAY_HOSTNAME, 11434))
        servers = (OLLAMA, own_name) if order == "loopback-first" else (own_name, OLLAMA)
        encoded = encode_declared_servers(servers)
        decoded = decode_declared_servers(encoded)
        assert len(decoded) == 1
        assert set(decoded[0]) == {*OLLAMA, *own_name}
        raw_pair = f"{encode_targets(servers[0])};{encode_targets(servers[1])};"
        assert len(decode_declared_servers(raw_pair)) == 1

    def test_remote_hostname_on_same_port_stays_a_second_server(self) -> None:
        own_name = (LocalTarget("devbox", 11434), LocalTarget(GATEWAY_HOSTNAME, 11434))
        remote = (LocalTarget("lanbox", 11434),)
        decoded = decode_declared_servers(encode_declared_servers((OLLAMA, own_name, remote)))
        assert len(decoded) == 2
        assert set(decoded[0]) == {*OLLAMA, *own_name}
        assert decoded[1] == remote

    def test_own_hostname_on_different_port_or_portless_stays_separate(self) -> None:
        other_port = (LocalTarget("devbox", 8081), LocalTarget(GATEWAY_HOSTNAME, 8081))
        portless = (LocalTarget("localhost", None),)
        assert len(decode_declared_servers(encode_declared_servers((OLLAMA, other_port)))) == 2
        assert len(decode_declared_servers(encode_declared_servers((portless, other_port)))) == 2


class TestLegacyDeclaredServers:
    def test_loopback_spellings_on_one_port_are_one_server(self) -> None:
        assert decode_declared_servers("localhost:11434,127.0.0.1:11434,[::1]:11434") == (OLLAMA,)

    def test_unproven_host_address_spelling_counts_as_another_server(self) -> None:
        spec = "localhost:11434,192.168.2.13:11434"
        assert len(decode_declared_servers(spec)) == 2

    def test_host_address_spelling_joins_when_the_host_addresses_prove_it(self) -> None:
        spec = "localhost:11434,192.168.2.13:11434"
        assert decode_declared_servers(spec, HOST_IPS) == (
            (LocalTarget("localhost", 11434), LocalTarget("192.168.2.13", 11434)),
        )

    def test_grouped_spec_ignores_changed_host_addresses(self) -> None:
        server = (*OLLAMA, LocalTarget("192.168.2.13", 11434))
        assert decode_declared_servers(encode_declared_servers((server,)), ("10.0.0.5",)) == (server,)

    def test_same_port_legacy_declarations_stay_separate(self) -> None:
        assert len(decode_declared_servers("localhost:8080,10.0.0.7:8080")) == 2

    def test_loopback_spellings_on_different_ports_are_different_servers(self) -> None:
        assert len(decode_declared_servers("localhost:11434,127.0.0.1:8081")) == 2
