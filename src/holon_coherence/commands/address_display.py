from __future__ import annotations

import argparse
import ipaddress
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, NoReturn
from urllib.parse import urlsplit

from holon_coherence.command_errors import CommandExit

UNREADABLE_ADDRESS = "a value that cannot be read as an address"
_HOST_NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.?")
_HOST_AND_PORT_WORD = re.compile(r"[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class UserAddress:
    scheme: str
    host: str
    port: int | None
    spelled_host: str


def _is_readable_host(host: str) -> bool:
    if _HOST_NAME.fullmatch(host):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _spelled_host(netloc: str, host: str) -> str:
    host_info = netloc.rpartition("@")[2]
    spelled = host_info[1:].partition("]")[0] if host_info.startswith("[") else host_info.partition(":")[0]
    return spelled if spelled.lower() == host else host


def split_user_address(value: str) -> UserAddress | None:
    try:
        parts = urlsplit(value if "://" in value else f"http://{value}")
        explicit_port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname or not _is_readable_host(parts.hostname):
        return None
    return UserAddress(parts.scheme, parts.hostname, explicit_port, _spelled_host(parts.netloc, parts.hostname))


def displayable_address(value: str) -> str:
    address = split_user_address(value)
    if address is None:
        return UNREADABLE_ADDRESS
    host = f"[{address.spelled_host}]" if ":" in address.spelled_host else address.spelled_host
    port = f":{address.port}" if address.port is not None else ""
    return f"{address.scheme}://{host}{port}"


def displayable_endpoint(value: str) -> str:
    if split_user_address(value) is None and _HOST_AND_PORT_WORD.fullmatch(value):
        return value
    address = displayable_address(value)
    return address if "://" in value else address.removeprefix("http://")


class _EndpointFlagRefusal(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,
    ) -> NoReturn:
        raise CommandExit(
            1,
            f"Error: '{parser.prog}' does not take {option_string}.\n"
            "Nothing was started and nothing was sent.\n"
            "Declare the local model server with HOLON_LOCAL_LLM_BASE=<host:port> instead.",
        )


def refuse_endpoint_flags(parser: argparse.ArgumentParser) -> None:
    # why: argparse repeats the raw value of a shortened flag that fits more than one spelling.
    spellings = {
        flag[:end] for flag in ("--local-llm-base", "--local-llm-endpoint") for end in range(len("--lo"), len(flag) + 1)
    }
    parser.add_argument(*sorted(spellings), nargs="?", action=_EndpointFlagRefusal, help=argparse.SUPPRESS)
