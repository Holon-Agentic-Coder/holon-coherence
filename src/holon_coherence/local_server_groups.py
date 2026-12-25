from __future__ import annotations

import ipaddress
from collections.abc import Callable

from holon_coherence.host_local import (
    DECLARATION_END,
    GATEWAY_HOSTNAME,
    LocalTarget,
    decode_declared_servers,
    decode_targets,
    encode_declared_servers,
    encode_targets,
    is_loopback_host,
    parse_local_target,
)

__all__ = [
    "LOCAL_SERVER_PATH_PREFIX",
    "join_declared_specs",
    "parse_server_name",
    "server_name_prefix",
    "targets_on_this_machine",
]

LOCAL_SERVER_PATH_PREFIX = "/holon-local/"

# why: an encoded or userinfo-bearing name could be decoded downstream into a server other than the one checked here
_FORBIDDEN_NAME_PARTS = ("%", "@", "\\", "://", "#")


def parse_server_name(segment: str) -> LocalTarget | None:
    if not segment or any(part in segment for part in _FORBIDDEN_NAME_PARTS):
        return None
    target = parse_local_target(segment)
    if target is None or target.port is None:
        return None
    return target


def server_name_prefix(target: LocalTarget) -> str | None:
    if parse_server_name(target.canonical) != target:
        return None
    return f"{LOCAL_SERVER_PATH_PREFIX}{target.canonical}"


def _names_this_machine(target: LocalTarget) -> bool:
    return is_loopback_host(target.host) or target.host == GATEWAY_HOSTNAME


# why: a declared server of this machine carries a loopback or gateway spelling in its group, so a group without one
# why: is remote; a flat list predates remote servers and named only hosts of this machine
def targets_on_this_machine(spec: str | None) -> tuple[LocalTarget, ...]:
    if spec and DECLARATION_END not in spec:
        return decode_targets(spec)
    servers = decode_declared_servers(spec)
    return tuple(target for group in servers if any(map(_names_this_machine, group)) for target in group)


def _is_private_ip(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


# why: an old proxy wrote a port's whole loopback class beside its private host addresses; a user list does not
def _is_former_host_address(
    group: tuple[LocalTarget, ...], whole_loopback_ports: set[int | None], host_addresses: tuple[str, ...]
) -> bool:
    (target, *rest) = group
    return (
        not rest
        and target.port in whole_loopback_ports
        and _is_private_ip(target.host)
        and not is_loopback_host(target.host)
        and target.host not in host_addresses
    )


def _whole_loopback_ports(groups: tuple[tuple[LocalTarget, ...], ...]) -> set[int | None]:
    spelled = {(t.host, t.port) for group in groups for t in group}
    return {port for host, port in spelled if host == "localhost" and ("127.0.0.1", port) in spelled}


def _with_former_addresses(group: tuple[LocalTarget, ...], former: list[LocalTarget]) -> tuple[LocalTarget, ...]:
    joined = (t for t in former if any(s.port == t.port and is_loopback_host(s.host) for s in group))
    return (*group, *joined)


def _regrouped_servers(spec: str, host_addresses: tuple[str, ...]) -> tuple[tuple[LocalTarget, ...], ...]:
    groups = decode_declared_servers(spec, host_addresses)
    if not spec or DECLARATION_END in spec:
        return groups
    whole_loopback_ports = _whole_loopback_ports(groups)
    former = [g[0] for g in groups if _is_former_host_address(g, whole_loopback_ports, host_addresses)]
    kept = (g for g in groups if not _is_former_host_address(g, whole_loopback_ports, host_addresses))
    return tuple(_with_former_addresses(group, former) for group in kept)


def join_declared_specs(running_spec: str, declared_spec: str, host_addresses: Callable[[], tuple[str, ...]]) -> str:
    specs = (running_spec, declared_spec)
    flat_targets = decode_targets(",".join(specs))
    # why: an all-loopback legacy join decodes to the same servers flat; a host-address spelling needs its group
    if not any(DECLARATION_END in spec for spec in specs) and all(is_loopback_host(t.host) for t in flat_targets):
        return encode_targets(flat_targets)
    current = host_addresses() if any(spec and DECLARATION_END not in spec for spec in specs) else ()
    return encode_declared_servers(tuple(group for spec in specs for group in _regrouped_servers(spec, current)))
