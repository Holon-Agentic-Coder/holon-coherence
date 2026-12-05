from __future__ import annotations

import math
from collections.abc import Callable
from ipaddress import ip_address

from holon_coherence.commands.endpoints import inspector_url
from holon_coherence.host_addresses import is_usable_host_address
from holon_coherence.host_local import is_loopback_host
from holon_coherence.hybrid_cache import scrub_sensitive_data
from holon_coherence.metrics_math import (
    compute_decode_tps,
    compute_prefill_tps,
    compute_tail_prefill_tps,
    positive_seconds,
)
from holon_coherence.scrubbing import scrub_headers, scrub_payload

REDACTED = "[REDACTED]"


def scrub_payload_redacts_nested_auth() -> bool:
    return bool(scrub_payload({"config": {"auth": "x"}}) == {"config": {"auth": REDACTED}})


def scrub_payload_redacts_credentials_in_list() -> bool:
    return bool(scrub_payload([{"credentials": "x"}]) == [{"credentials": REDACTED}])


def scrub_payload_redacts_client_secret_and_refresh_token() -> bool:
    scrubbed = scrub_payload({"client_secret": "s", "refresh_token": "r"})
    return bool(scrubbed == {"client_secret": REDACTED, "refresh_token": REDACTED})


def scrub_headers_redacts_credential() -> bool:
    return scrub_headers({"Credential": "x"}) == {"credential": REDACTED}


def cache_scrub_redacts_nested_header_keys() -> bool:
    scrubbed = scrub_sensitive_data({"request": {"headers": {"X-Goog-Api-Key": "k", "Accept": "json"}}})
    return bool(scrubbed == {"request": {"headers": {"x-goog-api-key": REDACTED, "accept": "json"}}})


def inspector_url_carries_no_token() -> bool:
    return inspector_url(8081, "tok123") == "http://127.0.0.1:8081/"


def prefill_tps_is_tokens_over_ttft() -> bool:
    return compute_prefill_tps(1200, 0.6) == 2000.0


def prefill_tps_unmeasured_without_ttft() -> bool:
    return compute_prefill_tps(1200, 0) is None and compute_prefill_tps(1200, None) is None


def tail_prefill_tps_uses_uncached_tokens() -> bool:
    return compute_tail_prefill_tps(300, 0.6) == 500.0


def decode_tps_requires_streaming() -> bool:
    return compute_decode_tps(100, 2.0) is None


def decode_tps_streaming_window() -> bool:
    return compute_decode_tps(100, 2.0, streaming=True) == 50.0


def decode_tps_rejects_sub_floor_window() -> bool:
    return compute_decode_tps(100, 0.001, streaming=True) is None


def positive_seconds_rejects_unusable_values() -> bool:
    unusable = (math.nan, math.inf, True, -1, "x", 0)
    return all(positive_seconds(value) is None for value in unusable) and positive_seconds("0.5") == 0.5


def host_address_rejects_bridge_and_cgnat() -> bool:
    return not any(is_usable_host_address(ip_address(host)) for host in ("172.17.0.1", "100.64.0.1"))


def host_address_rejects_loopback_and_link_local() -> bool:
    hosts = ("127.0.0.1", "::1", "fe80::1", "169.254.1.1")
    return not any(is_usable_host_address(ip_address(host)) for host in hosts)


def host_address_accepts_private_lan() -> bool:
    return all(is_usable_host_address(ip_address(host)) for host in ("192.168.1.10", "10.0.0.5"))


def loopback_host_covers_localhost_names() -> bool:
    loopbacks = ("localhost", "foo.localhost", "127.0.0.2", "::1")
    return all(is_loopback_host(host) for host in loopbacks) and not is_loopback_host("example.com")


PROXY_HANDLERS: dict[str, Callable[[], bool]] = {
    "scrub_payload_redacts_nested_auth": scrub_payload_redacts_nested_auth,
    "scrub_payload_redacts_credentials_in_list": scrub_payload_redacts_credentials_in_list,
    "scrub_payload_redacts_client_secret_and_refresh_token": scrub_payload_redacts_client_secret_and_refresh_token,
    "scrub_headers_redacts_credential": scrub_headers_redacts_credential,
    "cache_scrub_redacts_nested_header_keys": cache_scrub_redacts_nested_header_keys,
    "inspector_url_carries_no_token": inspector_url_carries_no_token,
    "prefill_tps_is_tokens_over_ttft": prefill_tps_is_tokens_over_ttft,
    "prefill_tps_unmeasured_without_ttft": prefill_tps_unmeasured_without_ttft,
    "tail_prefill_tps_uses_uncached_tokens": tail_prefill_tps_uses_uncached_tokens,
    "decode_tps_requires_streaming": decode_tps_requires_streaming,
    "decode_tps_streaming_window": decode_tps_streaming_window,
    "decode_tps_rejects_sub_floor_window": decode_tps_rejects_sub_floor_window,
    "positive_seconds_rejects_unusable_values": positive_seconds_rejects_unusable_values,
    "host_address_rejects_bridge_and_cgnat": host_address_rejects_bridge_and_cgnat,
    "host_address_rejects_loopback_and_link_local": host_address_rejects_loopback_and_link_local,
    "host_address_accepts_private_lan": host_address_accepts_private_lan,
    "loopback_host_covers_localhost_names": loopback_host_covers_localhost_names,
}
