from __future__ import annotations

from collections.abc import Callable

from holon_coherence.host_addresses import detect_host_name
from holon_coherence.host_local import (
    DECLARATION_END,
    GATEWAY_HOSTNAME,
    LocalTarget,
    decode_declared_servers,
    decode_targets,
    encode_declared_servers,
    encode_targets,
    is_loopback_host,
    normalize_host,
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


def _is_this_machine_host(host: str, host_addresses: tuple[str, ...], own_host_name: str) -> bool:
    return host in host_addresses or (bool(own_host_name) and host == own_host_name)


# why: the container cannot detect host addresses, so a lone host address must carry the gateway spelling to count
def _with_gateway_spelling(
    group: tuple[LocalTarget, ...], host_addresses: tuple[str, ...], own_host_name: str
) -> tuple[LocalTarget, ...]:
    if any(map(_names_this_machine, group)) or not any(
        _is_this_machine_host(t.host, host_addresses, own_host_name) for t in group
    ):
        return group
    return (*group, LocalTarget(GATEWAY_HOSTNAME, group[0].port))


# why: an older comma list cannot say which spellings were one server; only this machine's spellings are known alike
def _flat_servers(
    spec: str, host_addresses: tuple[str, ...], own_host_name: str
) -> tuple[tuple[LocalTarget, ...], ...]:
    servers: dict[object, tuple[LocalTarget, ...]] = {}
    for target in decode_targets(spec):
        is_local = _names_this_machine(target) or _is_this_machine_host(target.host, host_addresses, own_host_name)
        key = target.port if is_local else target
        servers[key] = (*servers.get(key, ()), target)
    return tuple(servers.values())


def _declared_servers(
    spec: str, host_addresses: tuple[str, ...], own_host_name: str
) -> tuple[tuple[LocalTarget, ...], ...]:
    if not spec or DECLARATION_END in spec:
        return decode_declared_servers(spec, host_addresses)
    return tuple(
        _with_gateway_spelling(group, host_addresses, own_host_name)
        for group in _flat_servers(spec, host_addresses, own_host_name)
    )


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
def declare_servers_of_this_machine(
    spec: str,
    host_addresses: Callable[[], tuple[str, ...]],
    host_name: Callable[[], str] | None = None,
) -> str:
    if _names_only_loopback((spec,)):
        return spec
    own_host_name = normalize_host((host_name or detect_host_name)())
    return encode_declared_servers(_declared_servers(spec, host_addresses(), own_host_name))


def join_declared_specs(
    running_spec: str,
    declared_spec: str,
    host_addresses: Callable[[], tuple[str, ...]],
    host_name: Callable[[], str] | None = None,
) -> str:
    specs = (running_spec, declared_spec)
    # why: an all-loopback legacy join decodes to the same servers flat; a host-address spelling needs its group
    if _names_only_loopback(specs):
        return encode_targets(decode_targets(",".join(specs)))
    has_flat = any(spec and DECLARATION_END not in spec for spec in specs)
    current = host_addresses() if has_flat else ()
    own_host_name = normalize_host((host_name or detect_host_name)()) if has_flat else ""
    running = _declared_servers(running_spec, current, own_host_name)
    declared = _declared_servers(declared_spec, current, own_host_name)
    return encode_declared_servers((*running, *declared))
