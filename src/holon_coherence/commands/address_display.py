from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

UNREADABLE_ADDRESS = "a value that cannot be read as an address"
_HOST_NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.?")


@dataclass(frozen=True)
class UserAddress:
    scheme: str
    host: str
    port: int | None


def _is_readable_host(host: str) -> bool:
    if _HOST_NAME.fullmatch(host):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def split_user_address(value: str) -> UserAddress | None:
    try:
        parts = urlsplit(value if "://" in value else f"http://{value}")
        explicit_port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname or not _is_readable_host(parts.hostname):
        return None
    return UserAddress(parts.scheme, parts.hostname, explicit_port)


def displayable_address(value: str) -> str:
    address = split_user_address(value)
    if address is None:
        return UNREADABLE_ADDRESS
    host = f"[{address.host}]" if ":" in address.host else address.host
    port = f":{address.port}" if address.port is not None else ""
    return f"{address.scheme}://{host}{port}"
