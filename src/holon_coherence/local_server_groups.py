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
    "declare_servers_of_this_machine",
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


# why: the container cannot detect host addresses, so a lone host address must carry the gateway spelling to count
def _with_gateway_spelling(group: tuple[LocalTarget, ...], host_addresses: tuple[str, ...]) -> tuple[LocalTarget, ...]:
    if any(map(_names_this_machine, group)) or not any(t.host in host_addresses for t in group):
        return group
    return (*group, LocalTarget(GATEWAY_HOSTNAME, group[0].port))


def _declared_servers(spec: str, host_addresses: tuple[str, ...]) -> tuple[tuple[LocalTarget, ...], ...]:
    groups = decode_declared_servers(spec, host_addresses)
    if not spec or DECLARATION_END in spec:
        return groups
    return tuple(_with_gateway_spelling(group, host_addresses) for group in groups)


def _running_servers(spec: str, host_addresses: tuple[str, ...]) -> tuple[tuple[LocalTarget, ...], ...]:
    groups = decode_declared_servers(spec, host_addresses)
    if not spec or DECLARATION_END in spec:
        return groups
    whole_loopback_ports = _whole_loopback_ports(groups)
    former = [g[0] for g in groups if _is_former_host_address(g, whole_loopback_ports, host_addresses)]
    kept = (g for g in groups if not _is_former_host_address(g, whole_loopback_ports, host_addresses))
    return tuple(_with_gateway_spelling(_with_former_addresses(g, former), host_addresses) for g in kept)


# why: the container groups a flat list without host addresses, the same way server selection does, so only its
# why: loopback and gateway spellings are this machine; the CLI declares a flat list before handing it over
def targets_on_this_machine(spec: str | None) -> tuple[LocalTarget, ...]:
    servers = decode_declared_servers(spec)
    return tuple(target for group in servers if any(map(_names_this_machine, group)) for target in group)


def _names_only_loopback(specs: tuple[str, ...]) -> bool:
    return not any(DECLARATION_END in spec for spec in specs) and all(
        is_loopback_host(t.host) for t in decode_targets(",".join(specs))
    )


# why: a typed flat list may name a host address alone, which the container could not tell from a remote server
def declare_servers_of_this_machine(spec: str, host_addresses: Callable[[], tuple[str, ...]]) -> str:
    if _names_only_loopback((spec,)):
        return spec
    return encode_declared_servers(_declared_servers(spec, host_addresses()))


def join_declared_specs(running_spec: str, declared_spec: str, host_addresses: Callable[[], tuple[str, ...]]) -> str:
    specs = (running_spec, declared_spec)
    # why: an all-loopback legacy join decodes to the same servers flat; a host-address spelling needs its group
    if _names_only_loopback(specs):
        return encode_targets(decode_targets(",".join(specs)))
    current = host_addresses() if any(spec and DECLARATION_END not in spec for spec in specs) else ()
    running, declared = _running_servers(running_spec, current), _declared_servers(declared_spec, current)
    return encode_declared_servers((*running, *declared))
