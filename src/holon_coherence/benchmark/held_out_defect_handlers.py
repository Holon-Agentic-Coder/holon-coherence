from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from holon_coherence.host_addresses import is_usable_host_address
from holon_coherence.hybrid_cache import scrub_sensitive_data
from holon_coherence.providers._common import merge_consecutive_roles, safe_int
from holon_coherence.scrubbing import scrub_headers, scrub_payload, scrub_string

REDACTED = "[REDACTED]"
NESTING_PAST_DEPTH_LIMIT = 51


def scrub_payload_redacts_x_api_key() -> bool:
    return bool(scrub_payload({"x-api-key": "abc123"})["x-api-key"] == REDACTED)


def scrub_payload_redacts_openai_api_key() -> bool:
    return bool(scrub_payload({"openai_api_key": "abc123"})["openai_api_key"] == REDACTED)


def scrub_string_redacts_query_secrets() -> bool:
    scrubbed = scrub_string("https://h/cb?client_secret=abc&password=hunter2")
    client_secrets = parse_qs(urlsplit(scrubbed).query).get("client_secret", [])
    return "hunter2" not in scrubbed and "abc" not in client_secrets


def scrub_payload_redacts_past_depth_limit() -> bool:
    data: dict[str, Any] = {"password": "p"}
    for _ in range(NESTING_PAST_DEPTH_LIMIT):
        data = {"a": data}
    return '"p"' not in json.dumps(scrub_payload(data))


def merge_roles_keeps_tool_calls() -> bool:
    merged = merge_consecutive_roles(
        [
            {"role": "assistant", "content": "a"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "t1"}]},
        ]
    )
    return (
        len(merged) == 1
        and "None" not in str(merged[0].get("content"))
        and merged[0].get("tool_calls") == [{"id": "t1"}]
    )


def scrub_payload_redacts_aws_secret_access_key() -> bool:
    scrubbed = scrub_payload({"aws_secret_access_key": "abc123"})
    return bool(scrubbed["aws_secret_access_key"] == REDACTED)


def scrub_payload_redacts_github_token() -> bool:
    scrubbed = scrub_payload({"github_token": "abc123"})
    return bool(scrubbed["github_token"] == REDACTED)


def scrub_string_redacts_refresh_token_query() -> bool:
    scrubbed = scrub_string("https://h/cb?refresh_token=abc123&id_token=zzz999")
    query = parse_qs(urlsplit(scrubbed).query)
    return "abc123" not in query.get("refresh_token", []) and "zzz999" not in query.get("id_token", [])


def scrub_string_redacts_url_userinfo_password() -> bool:
    scrubbed = scrub_string("https://user:hunter2@host/path")
    return "hunter2" not in scrubbed


def merge_roles_keeps_tool_results() -> bool:
    merged = merge_consecutive_roles(
        [
            {"role": "tool", "tool_call_id": "t1", "content": "r1"},
            {"role": "tool", "tool_call_id": "t2", "content": "r2"},
        ]
    )
    ids = [message.get("tool_call_id") for message in merged]
    return len(merged) == 2 and ids == ["t1", "t2"]


def safe_int_handles_infinity() -> bool:
    try:
        result = safe_int(float("inf"), default=7)
    except OverflowError:  # why: held_out_suite.TASK_ERRORS omits OverflowError, so this handler catches it locally
        return False
    return result == 7


def scrub_payload_redacts_webhook_secret() -> bool:
    scrubbed = scrub_payload({"webhook_secret": "abc123"})
    return bool(scrubbed["webhook_secret"] == REDACTED)


def scrub_payload_redacts_camel_case_token() -> bool:
    scrubbed = scrub_payload({"githubToken": "abc123"})
    return bool(scrubbed["githubToken"] == REDACTED)


def scrub_string_redacts_fragment_access_token() -> bool:
    scrubbed = scrub_string("https://h/cb#access_token=abc123&token_type=bearer")
    return "abc123" not in scrubbed


def scrub_string_redacts_leading_form_password() -> bool:
    scrubbed = scrub_string("password=hunter2&user=bob")
    return "hunter2" not in scrubbed


def scrub_string_redacts_empty_user_url_password() -> bool:
    scrubbed = scrub_string("https://:hunter2@host/path")
    return "hunter2" not in scrubbed


def scrub_headers_redacts_bytes_authorization() -> bool:
    scrubbed = scrub_headers([(b"authorization", b"Bearer abc123")])
    return "abc123" not in json.dumps(scrubbed)


def merge_roles_keeps_dict_content() -> bool:
    merged = merge_consecutive_roles(
        [
            {"role": "user", "content": {"type": "text", "text": "zzz999"}},
            {"role": "user", "content": [{"type": "text", "text": "abc123"}]},
        ]
    )
    rendered = json.dumps(merged)
    return "zzz999" in rendered and "abc123" in rendered


def host_address_rejects_mapped_bridge() -> bool:
    address = ipaddress.ip_address("::ffff:172.17.0.1")
    return is_usable_host_address(address) is False


def scrub_string_redacts_json_aws_secret_access_key() -> bool:
    line = '"aws_secret_access_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"'
    return "bPxRfiCY" not in scrub_string(line)


def scrub_string_redacts_bearer_header_line() -> bool:
    return "abc123opaque" not in scrub_string('curl -H "Authorization: Bearer abc123opaque" https://h/v1')


def scrub_payload_redacts_json_string_api_key() -> bool:
    return "abc123" not in json.dumps(scrub_payload({"arguments": '{"api_key": "abc123"}'}))


def scrub_string_redacts_private_key_query() -> bool:
    return "abc123" not in scrub_string("https://h/cb?private_key=abc123&state=ok")


def cache_scrub_redacts_header_pair_list() -> bool:
    entry = {"request": {"headers": [["authorization", "Bearer abc123"]]}}
    return "abc123" not in json.dumps(scrub_sensitive_data(entry))


DEFECT_HANDLERS: dict[str, Callable[[], bool]] = {
    "defect_scrub_payload_x_api_key": scrub_payload_redacts_x_api_key,
    "defect_scrub_payload_openai_api_key": scrub_payload_redacts_openai_api_key,
    "defect_scrub_string_query_secrets": scrub_string_redacts_query_secrets,
    "defect_scrub_payload_depth_fails_open": scrub_payload_redacts_past_depth_limit,
    "defect_merge_roles_drops_tool_calls": merge_roles_keeps_tool_calls,
    "defect_scrub_payload_aws_secret_access_key": scrub_payload_redacts_aws_secret_access_key,
    "defect_scrub_payload_github_token": scrub_payload_redacts_github_token,
    "defect_scrub_string_refresh_token_query": scrub_string_redacts_refresh_token_query,
    "defect_scrub_string_url_userinfo_password": scrub_string_redacts_url_userinfo_password,
    "defect_merge_roles_merges_tool_results": merge_roles_keeps_tool_results,
    "defect_safe_int_overflows_on_infinity": safe_int_handles_infinity,
    "defect_scrub_payload_webhook_secret": scrub_payload_redacts_webhook_secret,
    "defect_scrub_payload_camel_case_token": scrub_payload_redacts_camel_case_token,
    "defect_scrub_string_fragment_access_token": scrub_string_redacts_fragment_access_token,
    "defect_scrub_string_leading_form_password": scrub_string_redacts_leading_form_password,
    "defect_scrub_string_empty_user_url_password": scrub_string_redacts_empty_user_url_password,
    "defect_scrub_headers_bytes_authorization": scrub_headers_redacts_bytes_authorization,
    "defect_merge_roles_drops_dict_content": merge_roles_keeps_dict_content,
    "defect_host_address_accepts_mapped_bridge": host_address_rejects_mapped_bridge,
    "defect_scrub_string_json_aws_secret_access_key": scrub_string_redacts_json_aws_secret_access_key,
    "defect_scrub_string_bearer_header_line": scrub_string_redacts_bearer_header_line,
    "defect_scrub_payload_json_string_api_key": scrub_payload_redacts_json_string_api_key,
    "defect_scrub_string_private_key_query": scrub_string_redacts_private_key_query,
    "defect_cache_scrub_header_pair_list": cache_scrub_redacts_header_pair_list,
}
