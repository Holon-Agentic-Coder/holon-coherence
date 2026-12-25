from __future__ import annotations

import ipaddress
from collections.abc import Callable

from holon_coherence.host_local import (
    DECLARATION_END,
    LocalTarget,
    decode_declared_servers,
    decode_targets,
    encode_declared_servers,
    encode_targets,
    is_loopback_host,
    parse_local_target,
)

__all__ = ["LOCAL_SERVER_PATH_PREFIX", "join_declared_specs", "parse_server_name", "server_name_prefix"]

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


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _regrouped_servers(spec: str, host_addresses: tuple[str, ...]) -> tuple[tuple[LocalTarget, ...], ...]:
    groups = decode_declared_servers(spec, host_addresses)
    if not spec or DECLARATION_END in spec:
        return groups
    loopback_ports = {t.port for group in groups for t in group if is_loopback_host(t.host)}

    # why: legacy specs got a bare IP on a loopback port only from host addresses, so a lost one is that server
    def is_former_host_address(group: tuple[LocalTarget, ...]) -> bool:
        (target, *rest) = group
        return (
            not rest
            and target.port in loopback_ports
            and _is_ip_literal(target.host)
            and not is_loopback_host(target.host)
            and target.host not in host_addresses
        )

    former = [group[0] for group in groups if is_former_host_address(group)]
    return tuple(
        (*group, *(t for t in former if any(s.port == t.port and is_loopback_host(s.host) for s in group)))
        for group in groups
        if not is_former_host_address(group)
    )


def join_declared_specs(running_spec: str, declared_spec: str, host_addresses: Callable[[], tuple[str, ...]]) -> str:
    specs = (running_spec, declared_spec)
    flat_targets = decode_targets(",".join(specs))
    # why: an all-loopback legacy join decodes to the same servers flat; a host-address spelling needs its group
    if not any(DECLARATION_END in spec for spec in specs) and all(is_loopback_host(t.host) for t in flat_targets):
        return encode_targets(flat_targets)
    current = host_addresses() if any(spec and DECLARATION_END not in spec for spec in specs) else ()
    return encode_declared_servers(tuple(group for spec in specs for group in _regrouped_servers(spec, current)))
