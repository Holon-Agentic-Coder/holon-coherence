from __future__ import annotations

import ipaddress
import logging
import re
import socket
from collections.abc import Callable

_ROUTING_PROBE_ENDPOINTS = (
    (socket.AF_INET, ("8.8.8.8", 1)),
    (socket.AF_INET6, ("2001:4860:4860::8888", 1)),
)
_DOCKER_DEFAULT_BRIDGE_NETWORK = ipaddress.ip_network("172.17.0.0/16")
_CGNAT_RFC6598_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_EXCLUDED_HOST_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    _DOCKER_DEFAULT_BRIDGE_NETWORK,
    _CGNAT_RFC6598_NETWORK,
)


def probe_routing_addresses() -> set[str]:
    probe_addresses: set[str] = set()
    for family, endpoint in _ROUTING_PROBE_ENDPOINTS:
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.connect(endpoint)
                probe_addresses.add(sock.getsockname()[0])
        except OSError:
            continue
    return probe_addresses


def hostname_addresses() -> set[str]:
    addresses: set[str] = set()
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None)
        for info in infos:
            addresses.add(str(info[4][0]))
    except OSError as exc:
        logging.debug("hostname_addresses: hostname lookup failed: %s", exc)
    return addresses


def is_usable_host_address(parsed: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # why: an IPv4-mapped IPv6 address reaches the same interface as its embedded IPv4 address
    mapped = parsed.ipv4_mapped if isinstance(parsed, ipaddress.IPv6Address) else None
    resolved = parsed if mapped is None else mapped
    if resolved.is_loopback or resolved.is_link_local or resolved.is_multicast or resolved.is_unspecified:
        return False
    return not any(resolved.version == net.version and resolved in net for net in _EXCLUDED_HOST_NETWORKS)


def _parse_ipv4_part(part: str) -> int | None:
    if not part or not part.isascii():
        return None
    if part.startswith(("0x", "0X")):
        digits = part[2:]
        return int(digits, 16) if digits and all(ch in "0123456789abcdefABCDEF" for ch in digits) else None
    if len(part) > 1 and part.startswith("0"):
        return int(part, 8) if all(ch in "01234567" for ch in part) else None
    return int(part, 10) if part.isdecimal() else None


_INET_ATON_SPECS: dict[int, tuple[tuple[int, int], ...]] = {
    1: ((0xFFFFFFFF, 0),),
    2: ((0xFF, 24), (0xFFFFFF, 0)),
    3: ((0xFF, 24), (0xFF, 16), (0xFFFF, 0)),
    4: ((0xFF, 24), (0xFF, 16), (0xFF, 8), (0xFF, 0)),
}


def _parse_inet_aton(cleaned: str) -> ipaddress.IPv4Address | None:
    parts = cleaned.split(".")
    spec = _INET_ATON_SPECS.get(len(parts))
    if spec is None:
        return None
    total = 0
    for part, (limit, shift) in zip(parts, spec, strict=True):
        val = _parse_ipv4_part(part)
        if val is None or val > limit:
            return None
        total |= val << shift
    return ipaddress.IPv4Address(total)


def parse_ip_lenient(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = host.strip().strip("[]").split("%", 1)[0].rstrip(".")
    if not cleaned:
        return None
    try:
        parsed = ipaddress.ip_address(cleaned)
    except ValueError:
        return _parse_inet_aton(cleaned)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def is_local_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, host_addresses: tuple[str, ...] = ()) -> bool:
    return ip.is_loopback or ip.is_unspecified or str(ip) in host_addresses


_LOCAL_MACHINE_NAMES = frozenset({"localhost", "ip6-localhost", "ip6-loopback"})


def own_host_names(host_name: Callable[[], str] | None = None) -> frozenset[str]:
    raw = ((host_name or socket.gethostname)() or "").strip().rstrip(".").lower()
    if not raw:
        return frozenset()
    short = raw.split(".", 1)[0]
    return frozenset({raw, short}) if short else frozenset({raw})


def syntactically_reaches_this_machine(
    host: str, host_addresses: tuple[str, ...] = (), host_name: Callable[[], str] | None = None
) -> bool:
    normalized = host.strip().strip("[]").split("%", 1)[0].rstrip(".").lower()
    if not normalized:
        return False
    if (
        normalized in _LOCAL_MACHINE_NAMES
        or normalized.endswith(".localhost")
        or normalized in own_host_names(host_name)
    ):
        return True
    parsed = parse_ip_lenient(normalized)
    return parsed is not None and is_local_ip(parsed, host_addresses)


_BRACKETED_AUTHORITY_RE = re.compile(r"^\[([^\]]+)\](?::([0-9]{1,5}))?$")
_AUTHORITY_SEP_RE = re.compile(r"[/?#]")


def _valid_port(port_text: str | None) -> int | None:
    if not port_text or not (port_text.isascii() and port_text.isdecimal() and len(port_text) <= 5):
        return None
    port = int(port_text)
    return port if 1 <= port <= 65535 else None


def parse_authority(raw: str) -> tuple[str, int | None]:
    value = raw.strip()
    if not value:
        return "", None
    scheme, sep, rest = value.partition("://")
    authority = _AUTHORITY_SEP_RE.split(rest if sep else value, maxsplit=1)[0].strip()
    default_port = {"http": 80, "https": 443}.get(scheme.lower()) if sep else None
    if match := _BRACKETED_AUTHORITY_RE.match(authority):
        host = match.group(1).strip().strip("[]").split("%", 1)[0].rstrip(".").lower()
        return host, _valid_port(match.group(2)) or default_port
    if authority.count(":") == 1:
        head, _, tail = authority.rpartition(":")
        if (port := _valid_port(tail)) is not None:
            return head.strip().strip("[]").split("%", 1)[0].rstrip(".").lower(), port
    return authority.strip().strip("[]").split("%", 1)[0].rstrip(".").lower(), default_port


def resolve_host_addresses(host: str, port: int) -> tuple[str, ...]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return tuple(dict.fromkeys(str(info[4][0]).strip("[]").split("%", 1)[0] for info in infos))
