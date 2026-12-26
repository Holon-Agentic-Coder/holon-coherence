from __future__ import annotations

import re
from typing import NamedTuple

from holon_coherence.host_local import LocalTarget
from holon_coherence.local_server_groups import LOCAL_SERVER_PATH_PREFIX, parse_server_name, server_name_prefix

__all__ = [
    "LocalServerChoice",
    "ServerName",
    "choose_local_server",
    "read_server_name",
]

MALFORMED_NAME_STATUS = 400
UNMATCHED_SERVER_STATUS = 421

UNNAMED_WITH_SEVERAL_SERVERS_ADVICE = (
    "a session started by holon-coherence names its own server; for requests without a name, use one local server "
    "at a time, or stop the proxy with `holon-coherence stop` before switching to another local server; a declared "
    "server stays declared until the proxy is stopped with `holon-coherence stop`"
)
PORTLESS_SERVERS_ADVICE = "declare the local server with a port so a request can name it"
PORTLESS_SERVER_REFUSAL = (
    "local server {host} was declared without a port, and its requests would reach this proxy again; "
    "declare it with a port, for example --local-llm-base {host}:11434"
)


class ServerName(NamedTuple):
    target: LocalTarget | None
    remaining_path: str
    malformed: bool = False


class LocalServerChoice(NamedTuple):
    target: LocalTarget | None
    refusal: str | None = None
    status: int = 200


_LOCAL_PREFIX_RE = re.compile(r"^(?:/|%(?:25)*2[fF])+holon-local(?:/|%(?:25)*2[fF])")


def read_server_name(path: str) -> ServerName:
    match = _LOCAL_PREFIX_RE.match(path)
    if match is None:
        return ServerName(None, path)
    rest = path[match.end() :]
    cut = min((i for i in (rest.find("/"), rest.find("?")) if i >= 0), default=len(rest))
    segment, tail = rest[:cut], rest[cut:]
    remaining = tail if tail.startswith("/") else f"/{tail}"
    target = parse_server_name(segment)
    return ServerName(target, remaining, malformed=target is None)


def _describe_server(group: tuple[LocalTarget, ...]) -> str:
    if group[0].port is None:
        return f"[{group[0].canonical}] (no port, cannot be named)"
    return f"[{group[0].canonical}]"


def _describe(servers: tuple[tuple[LocalTarget, ...], ...]) -> str:
    return " ".join(map(_describe_server, servers)) or "none"


def _naming_hint(servers: tuple[tuple[LocalTarget, ...], ...]) -> str:
    if servers and all(server_name_prefix(group[0]) is None for group in servers):
        return PORTLESS_SERVERS_ADVICE
    return f"name one with the path prefix {LOCAL_SERVER_PATH_PREFIX}<host>:<port>/ in front of the API path"


def _refuse(
    reason: str, servers: tuple[tuple[LocalTarget, ...], ...], status: int, advice: str = ""
) -> LocalServerChoice:
    message = (
        f"holon-coherence: refused local request ({reason}); declared local servers: {_describe(servers)}; "
        f"{_naming_hint(servers)}"
    )
    return LocalServerChoice(None, f"{message}; {advice}" if advice else message, status)


def _refuse_portless(host: str, servers: tuple[tuple[LocalTarget, ...], ...]) -> LocalServerChoice:
    return LocalServerChoice(
        None,
        f"holon-coherence: refused local request; {PORTLESS_SERVER_REFUSAL.format(host=host)}; "
        f"declared local servers: {_describe(servers)}",
        UNMATCHED_SERVER_STATUS,
    )


def _choose_named(target: LocalTarget, servers: tuple[tuple[LocalTarget, ...], ...]) -> LocalServerChoice:
    if any(target in group for group in servers):
        return LocalServerChoice(target)
    if LocalTarget(target.host) in (spelling for group in servers for spelling in group):
        return _refuse_portless(target.host, servers)
    return _refuse(f"{target.canonical} is not a declared local server", servers, UNMATCHED_SERVER_STATUS)


def choose_local_server(name: ServerName, servers: tuple[tuple[LocalTarget, ...], ...]) -> LocalServerChoice | None:
    if name.malformed:
        return _refuse("unreadable local server name", servers, MALFORMED_NAME_STATUS)
    if name.target is not None:
        return _choose_named(name.target, servers)
    if not servers:
        return None
    if len(servers) == 1:
        # why: a request without a name reached this proxy's own port, which a portless server would keep
        if servers[0][0].port is None:
            return _refuse_portless(servers[0][0].host, servers)
        return LocalServerChoice(servers[0][0])
    return _refuse(
        f"{len(servers)} local servers are declared and the request names none",
        servers,
        UNMATCHED_SERVER_STATUS,
        UNNAMED_WITH_SEVERAL_SERVERS_ADVICE,
    )
