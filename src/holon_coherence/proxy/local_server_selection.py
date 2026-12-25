from __future__ import annotations

from typing import NamedTuple

from holon_coherence.host_local import LocalTarget, parse_local_target

__all__ = [
    "LOCAL_SERVER_PATH_PREFIX",
    "LocalServerChoice",
    "ServerName",
    "choose_local_server",
    "read_server_name",
]

LOCAL_SERVER_PATH_PREFIX = "/holon-local/"
MALFORMED_NAME_STATUS = 400
UNMATCHED_SERVER_STATUS = 421

UNNAMED_WITH_SEVERAL_SERVERS_ADVICE = (
    "harness base addresses do not name a local server yet, so use one local server at a time, "
    "or stop the proxy with `holon-coherence stop` before switching to another local server"
)

# why: an encoded or userinfo-bearing name could be decoded downstream into a server other than the one checked here
_FORBIDDEN_NAME_PARTS = ("%", "@", "\\", "://", "#")


class ServerName(NamedTuple):
    target: LocalTarget | None
    remaining_path: str
    malformed: bool = False


class LocalServerChoice(NamedTuple):
    target: LocalTarget | None
    refusal: str | None = None
    status: int = 200


def _parse_name(segment: str) -> LocalTarget | None:
    if not segment or any(part in segment for part in _FORBIDDEN_NAME_PARTS):
        return None
    target = parse_local_target(segment)
    if target is None or target.port is None:
        return None
    return target


def read_server_name(path: str) -> ServerName:
    if not path.startswith(LOCAL_SERVER_PATH_PREFIX):
        return ServerName(None, path)
    rest = path[len(LOCAL_SERVER_PATH_PREFIX) :]
    cut = min((i for i in (rest.find("/"), rest.find("?")) if i >= 0), default=len(rest))
    segment, tail = rest[:cut], rest[cut:]
    remaining = tail if tail.startswith("/") else f"/{tail}"
    target = _parse_name(segment)
    return ServerName(target, remaining, malformed=target is None)


def _describe(servers: tuple[tuple[LocalTarget, ...], ...]) -> str:
    return " ".join(f"[{group[0].canonical}]" for group in servers) or "none"


def _refuse(
    reason: str, servers: tuple[tuple[LocalTarget, ...], ...], status: int, advice: str = ""
) -> LocalServerChoice:
    message = (
        f"holon-coherence: refused local request ({reason}); declared local servers: {_describe(servers)}; "
        f"name one with the path prefix {LOCAL_SERVER_PATH_PREFIX}<host>:<port>/ in front of the API path"
    )
    return LocalServerChoice(None, f"{message}; {advice}" if advice else message, status)


def _choose_named(target: LocalTarget, servers: tuple[tuple[LocalTarget, ...], ...]) -> LocalServerChoice:
    if any(target in group for group in servers):
        return LocalServerChoice(target)
    return _refuse(f"{target.canonical} is not a declared local server", servers, UNMATCHED_SERVER_STATUS)


def choose_local_server(name: ServerName, servers: tuple[tuple[LocalTarget, ...], ...]) -> LocalServerChoice | None:
    if name.malformed:
        return _refuse("unreadable local server name", servers, MALFORMED_NAME_STATUS)
    if name.target is not None:
        return _choose_named(name.target, servers)
    if not servers:
        return None
    if len(servers) == 1:
        return LocalServerChoice(servers[0][0])
    return _refuse(
        f"{len(servers)} local servers are declared and the request names none",
        servers,
        UNMATCHED_SERVER_STATUS,
        UNNAMED_WITH_SEVERAL_SERVERS_ADVICE,
    )
