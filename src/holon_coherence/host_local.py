from __future__ import annotations

import contextlib
import ipaddress
import logging
import re
import socket
from collections.abc import Callable
from typing import NamedTuple

from holon_coherence.host_addresses import hostname_addresses, is_usable_host_address, probe_routing_addresses
from holon_coherence.settings import CoherenceSettings
from holon_coherence.settings import in_container as in_container

GATEWAY_HOSTNAME = "host.docker.internal"
HOST_LOCAL_ENV_VAR = "HOLON_HOST_LOCAL_HOSTS"
NO_PROXY_WILDCARD = "*"
DECLARATION_END = ";"

_LOOPBACK_NAMES = frozenset({"localhost", "ip6-localhost", "ip6-loopback"})
_CANONICAL_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")

_HOST_CHARS_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]+$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*$")
_SPLIT_SPEC_RE = re.compile(r"[,;\s]+")
_SPLIT_AUTHORITY_RE = re.compile(r"[/?#]")


class LocalTarget(NamedTuple):
    host: str
    port: int | None = None

    @property
    def canonical(self) -> str:
        if self.port is None:
            return self.host
        return f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"


class RewriteDecision(NamedTuple):
    address: tuple[str, int] | None
    reason: str

    @property
    def should_rewrite(self) -> bool:
        return self.address is not None


class PruningPlan(NamedTuple):
    keep: tuple[str, ...]
    remove: tuple[str, ...]
    blocked_by_wildcard: bool

    @property
    def intercepted(self) -> bool:
        return bool(self.remove) and not self.blocked_by_wildcard


class PruningResult(NamedTuple):
    value: str
    plan: PruningPlan


def normalize_host(raw: str) -> str:
    return raw.strip().strip("[]").split("%", 1)[0].rstrip(".").lower()


def is_loopback_host(host: str) -> bool:
    normalized = normalize_host(host)
    if normalized in _LOOPBACK_NAMES or normalized.endswith(".localhost"):
        return True
    parsed = _parse_ip_or_none(normalized)
    return parsed is not None and parsed.is_loopback


def _split_bracketed(value: str) -> tuple[str | None, str | None]:
    match = re.match(r"^\[([^\]]+)\](?::([0-9]{1,5}))?$", value)
    return (match.group(1), match.group(2)) if match else (None, None)


def _split_unbracketed(value: str) -> tuple[str | None, str | None]:
    # why: in an unbracketed IPv6 literal such as fe80::1 the last group is an address part, not a port
    if value.count(":") > 1:
        try:
            ipaddress.IPv6Address(value)
        except ValueError:
            return None, None  # why: reject malformed strings like ':::11434' instead of guessing a port
        return value, None
    head, sep, tail = value.rpartition(":")
    if tail.isascii() and tail.isdecimal() and len(tail) <= 5:
        return head, tail
    if sep:  # why: 'host:notaport' or 'host:' is a mistake, not a portless host or unbracketed IPv6
        return None, None
    return value, None


def _is_dialable_host(host: str) -> bool:
    # why: 0.0.0.0 and :: are bind addresses, not endpoints anyone can dial
    return bool(host) and _HOST_CHARS_RE.match(host) is not None and not _is_unspecified_address(host)


def _split_authority(value: str) -> tuple[str | None, int | None]:
    value = value.strip()
    raw_host, port_text = _split_bracketed(value) if value.startswith("[") else _split_unbracketed(value)
    if raw_host is None:
        return None, None
    host = normalize_host(raw_host)
    if not _is_dialable_host(host):
        return None, None
    if port_text is None:
        return host, None
    port = int(port_text)
    if not (1 <= port <= 65535):
        return None, None
    return host, port


def _is_unspecified_address(host: str) -> bool:
    parsed = _parse_ip_or_none(host)
    return parsed is not None and parsed.is_unspecified


def parse_local_target(raw: str | None) -> LocalTarget | None:
    value = (raw or "").strip()
    if not value:
        return None
    scheme = None
    if "://" in value:
        scheme_part, _, remainder = value.partition("://")
        if not _SCHEME_RE.match(scheme_part):
            return None
        scheme, value = scheme_part.lower(), remainder
    host, port = _split_authority(_SPLIT_AUTHORITY_RE.split(value, 1)[0])
    if host is None:
        return None
    if port is None:
        port = {"http": 80, "https": 443}.get(scheme or "")
    return LocalTarget(host, port)


_parse_url = parse_local_target


def _parse_ip_or_none(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not host:
        return None
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def detect_host_addresses() -> tuple[str, ...]:
    addresses: set[str] = set(probe_routing_addresses())
    # why: hostname resolution is only a fallback when the UDP routing probes found nothing, e.g. on an offline host
    if not addresses:
        addresses = hostname_addresses()

    logging.debug("detect_host_addresses: raw candidates before filtering: %s", addresses)

    cleaned: set[str] = set()
    for raw in addresses:
        host = normalize_host(raw)
        parsed = _parse_ip_or_none(host)
        if parsed is not None and is_usable_host_address(parsed):
            cleaned.add(host)
    return tuple(sorted(cleaned))


def resolve_gateway_address() -> str | None:
    try:
        infos = socket.getaddrinfo(GATEWAY_HOSTNAME, None, type=socket.SOCK_STREAM)
    except OSError:
        return None

    fallback: str | None = None
    for info in infos:
        host = normalize_host(str(info[4][0]))
        try:
            parsed = ipaddress.ip_address(host)
        except ValueError:
            continue
        if parsed.is_loopback or parsed.is_unspecified:
            continue
        if parsed.version == 4:
            return host
        fallback = fallback or host
    return fallback


def expand_equivalence_class(target: LocalTarget, host_addresses: tuple[str, ...] = ()) -> tuple[LocalTarget, ...]:
    hosts = {target.host}
    if is_loopback_host(target.host):
        hosts.update(_CANONICAL_LOOPBACK_HOSTS)
        hosts.update(host_addresses)
    elif target.host in host_addresses:
        hosts.update(host_addresses)
    if target.host != GATEWAY_HOSTNAME:
        hosts.discard(GATEWAY_HOSTNAME)
    return tuple(LocalTarget(host, target.port) for host in sorted(hosts))


def encode_targets(targets: tuple[LocalTarget, ...]) -> str:
    return ",".join(dict.fromkeys(target.canonical for target in targets))


def _join_groups(
    groups: tuple[tuple[LocalTarget, ...], ...],
    belongs: Callable[[tuple[LocalTarget, ...], tuple[LocalTarget, ...]], bool],
) -> tuple[tuple[LocalTarget, ...], ...]:
    merged: list[tuple[LocalTarget, ...]] = []
    for group in filter(None, groups):
        owner = next((i for i, kept in enumerate(merged) if belongs(kept, group)), None)
        if owner is None:
            merged.append(group)
        else:
            merged[owner] = (*merged[owner], *group)
    return tuple(merged)


def _same_declared_server(kept: tuple[LocalTarget, ...], group: tuple[LocalTarget, ...]) -> bool:
    if not set(kept).isdisjoint(group):
        return True
    kept_ports = {t.port for t in kept if is_loopback_host(t.host) or t.host == GATEWAY_HOSTNAME}
    return any(t.port in kept_ports for t in group if is_loopback_host(t.host) or t.host == GATEWAY_HOSTNAME)


def encode_declared_servers(servers: tuple[tuple[LocalTarget, ...], ...]) -> str:
    # why: spellings of one server (shared target or same-port loopback/gateway) join the first group
    joined = _join_groups(servers, _same_declared_server)
    return "".join(encode_targets(group) + DECLARATION_END for group in joined)


def decode_targets(spec: str | None) -> tuple[LocalTarget, ...]:
    parsed = (parse_local_target(token) for token in _SPLIT_SPEC_RE.split((spec or "").strip()) if token)
    return tuple({target.canonical: target for target in parsed if target is not None}.values())


def decode_declared_servers(
    spec: str | None, host_addresses: tuple[str, ...] = ()
) -> tuple[tuple[LocalTarget, ...], ...]:
    if spec and DECLARATION_END in spec:
        groups = tuple(group for group in map(decode_targets, spec.split(DECLARATION_END)) if group)
        return tuple(tuple(dict.fromkeys(group)) for group in _join_groups(groups, _same_declared_server))
    singles = tuple((target,) for target in decode_targets(spec))
    return _join_groups(
        singles,
        lambda kept, group: (
            group[0] in expand_equivalence_class(kept[0], host_addresses) or _same_declared_server(kept, group)
        ),
    )


def targets_from_env(environ: dict[str, str] | None = None) -> tuple[LocalTarget, ...]:
    return decode_targets(CoherenceSettings.from_env(environ).host_local_hosts)


def _rewrite_skip_reason(
    normalized: str, port: int, targets: tuple[LocalTarget, ...], proxy_ports: tuple[int, ...]
) -> str | None:
    if not targets:
        return "not-configured"
    if normalized == GATEWAY_HOSTNAME:
        return "already-gateway"
    if port in proxy_ports:
        return "proxy-own-port"
    return None


def _is_allow_listed(normalized: str, port: int, targets: tuple[LocalTarget, ...], loopback: bool) -> bool:
    if loopback:
        return any(
            (is_loopback_host(t.host) or t.host == GATEWAY_HOSTNAME) and (t.port is None or t.port == port)
            for t in targets
        )
    return any(t.host == normalized and (t.port is None or t.port == port) for t in targets)


def decide_rewrite(
    host: str | None,
    port: int | None,
    targets: tuple[LocalTarget, ...],
    gateway_ip: str | None,
    proxy_ports: tuple[int, ...] = (),
) -> RewriteDecision:
    if not host or port is None:
        return RewriteDecision(None, "no-authority")

    normalized = normalize_host(host)
    skip_reason = _rewrite_skip_reason(normalized, port, targets, proxy_ports)
    if skip_reason is not None:
        return RewriteDecision(None, skip_reason)

    loopback = is_loopback_host(normalized)
    if not _is_allow_listed(normalized, port, targets, loopback):
        return RewriteDecision(None, "not-allow-listed")

    if not gateway_ip:
        return RewriteDecision(None, "gateway-unresolved")
    return RewriteDecision((gateway_ip, port), "loopback" if loopback else "allow-listed")


def parse_no_proxy(value: str | None) -> tuple[str, ...]:
    tokens = (stripped for token in (value or "").split(",") if (stripped := token.strip()))
    return tuple(dict.fromkeys(tokens))


def _entry_matches(entry: str, equivalence_hosts: frozenset[str], port: int | None) -> bool:
    stripped = entry.strip()
    if stripped == NO_PROXY_WILDCARD:
        return False
    if stripped.startswith("*."):
        stripped = stripped[2:]
    stripped = stripped.lstrip(".")
    host, entry_port = _split_authority(stripped)
    if host is None or host not in equivalence_hosts:
        return False
    return entry_port is None or port is None or entry_port == port


def plan_no_proxy_pruning(
    no_proxy_value: str | None,
    target: LocalTarget,
    host_addresses: tuple[str, ...] = (),
) -> PruningPlan:
    entries = parse_no_proxy(no_proxy_value)
    if not entries:
        return PruningPlan((), (), False)

    equivalence_hosts = frozenset(entry.host for entry in expand_equivalence_class(target, host_addresses))
    remove = tuple(entry for entry in entries if _entry_matches(entry, equivalence_hosts, target.port))
    keep = tuple(entry for entry in entries if entry not in remove)
    return PruningPlan(keep=keep, remove=remove, blocked_by_wildcard=NO_PROXY_WILDCARD in entries)


def apply_no_proxy_pruning(no_proxy_value: str | None, plan: PruningPlan) -> PruningResult:
    if plan.blocked_by_wildcard:
        return PruningResult(no_proxy_value or "", plan)
    return PruningResult(",".join(plan.keep), plan)


def rewrite_connection(
    data: object,
    targets: tuple[LocalTarget, ...],
    gateway_ip: str | None,
    proxy_ports: tuple[int, ...] = (),
) -> RewriteDecision:
    server = getattr(data, "server", None)
    address = getattr(server, "address", None) if server is not None else None
    if not address:
        return RewriteDecision(None, "no-authority")

    decision = decide_rewrite(address[0], address[1], targets, gateway_ip, proxy_ports)
    if decision.should_rewrite and server is not None:
        with contextlib.suppress(Exception):
            server.address = decision.address
    return decision
