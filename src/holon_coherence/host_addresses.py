from __future__ import annotations

import ipaddress
import logging
import socket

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


def detect_host_name() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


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
