from __future__ import annotations

import ipaddress
import logging
import socket

import pytest

from holon_coherence.host_addresses import hostname_addresses, is_usable_host_address


def test_hostname_addresses_returns_resolved_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    queried: list[object] = []

    def fake_getaddrinfo(host: object, *args: object, **kwargs: object) -> list[tuple[object, ...]]:
        queried.append(host)
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.20", 0)),
            (socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("192.168.1.20", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fd00::20", 0, 0, 0)),
        ]

    monkeypatch.setattr(socket, "gethostname", lambda: "coherence-host")
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    assert hostname_addresses() == {"192.168.1.20", "fd00::20"}
    assert queried == ["coherence-host"]


def _raise_gaierror(*args: object, **kwargs: object) -> list[tuple[object, ...]]:
    raise socket.gaierror(-2, "Name or service not known")


def _raise_hostname_oserror() -> str:
    raise OSError("hostname unavailable")


@pytest.mark.parametrize(
    ("target", "replacement", "expected_text"),
    [
        ("getaddrinfo", _raise_gaierror, "Name or service not known"),
        ("gethostname", _raise_hostname_oserror, "hostname unavailable"),
    ],
)
def test_hostname_addresses_logs_lookup_failure_and_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    target: str,
    replacement: object,
    expected_text: str,
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "coherence-host")
    monkeypatch.setattr(socket, target, replacement)
    caplog.set_level(logging.DEBUG)

    assert hostname_addresses() == set()
    records = [record for record in caplog.records if record.levelno == logging.DEBUG]
    assert len(records) == 1
    assert "hostname lookup failed" in records[0].getMessage()
    assert expected_text in records[0].getMessage()


@pytest.mark.parametrize(
    ("address", "usable"),
    [
        ("::ffff:172.17.0.1", False),
        ("::ffff:100.64.0.1", False),
        ("172.17.0.1", False),
        ("100.64.0.1", False),
        ("::ffff:192.168.1.5", True),
        ("192.168.1.5", True),
        ("2001:db8::1", True),
    ],
)
def test_is_usable_host_address_judges_mapped_ipv6_by_embedded_ipv4(address: str, usable: bool) -> None:
    assert is_usable_host_address(ipaddress.ip_address(address)) is usable
