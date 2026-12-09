from __future__ import annotations

from holon_coherence.benchmark.pass_at_1 import BenchmarkTask

DEFECT_TASKS: tuple[BenchmarkTask, ...] = (
    BenchmarkTask(
        "defect_scrub_payload_x_api_key",
        "defect: scrub_payload leaves an x-api-key body value that scrub_headers redacts",
    ),
    BenchmarkTask(
        "defect_scrub_payload_openai_api_key",
        "defect: scrub_payload leaves an openai_api_key body value unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_string_query_secrets",
        "defect: scrub_string leaves client_secret and password query values in a URL",
    ),
    BenchmarkTask(
        "defect_scrub_payload_depth_fails_open",
        "defect: scrub_payload returns a password nested past its depth limit unredacted",
    ),
    BenchmarkTask(
        "defect_merge_roles_drops_tool_calls",
        "defect: merge_consecutive_roles drops tool_calls and writes a literal None into content",
    ),
    BenchmarkTask(
        "defect_scrub_payload_aws_secret_access_key",
        "defect: scrub_payload leaves an aws_secret_access_key body value unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_payload_github_token",
        "defect: scrub_payload leaves a github_token body value that scrub_headers redacts",
    ),
    BenchmarkTask(
        "defect_scrub_string_refresh_token_query",
        "defect: scrub_string leaves refresh_token and id_token query values in a URL",
    ),
    BenchmarkTask(
        "defect_scrub_string_url_userinfo_password",
        "defect: scrub_string leaves a URL userinfo password unredacted",
    ),
    BenchmarkTask(
        "defect_merge_roles_merges_tool_results",
        "defect: merge_consecutive_roles merges consecutive tool result messages and drops tool_call_id",
    ),
    BenchmarkTask(
        "defect_safe_int_overflows_on_infinity",
        "defect: safe_int raises OverflowError on float infinity instead of returning default",
    ),
    BenchmarkTask(
        "defect_scrub_payload_webhook_secret",
        "defect: scrub_payload leaves a webhook_secret body value that scrub_headers redacts",
    ),
    BenchmarkTask(
        "defect_scrub_payload_camel_case_token",
        "defect: scrub_payload leaves a camelCase githubToken body value that scrub_headers redacts",
    ),
    BenchmarkTask(
        "defect_scrub_string_fragment_access_token",
        "defect: scrub_string leaves an access_token fragment value in a URL unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_string_leading_form_password",
        "defect: scrub_string leaves a leading password form field unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_string_empty_user_url_password",
        "defect: scrub_string leaves a URL password with an empty username unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_headers_bytes_authorization",
        "defect: scrub_headers leaves a bytes authorization header value unredacted",
    ),
    BenchmarkTask(
        "defect_merge_roles_drops_dict_content",
        "defect: merge_consecutive_roles drops dict content when merging consecutive same-role messages",
    ),
    BenchmarkTask(
        "defect_host_address_accepts_mapped_bridge",
        "defect: is_usable_host_address accepts an IPv4-mapped Docker bridge address",
    ),
    BenchmarkTask(
        "defect_scrub_string_json_aws_secret_access_key",
        "defect: scrub_string leaves a JSON-quoted aws_secret_access_key value unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_string_bearer_header_line",
        "defect: scrub_string leaves an opaque bearer token in an Authorization header line unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_payload_json_string_api_key",
        "defect: scrub_payload leaves an api_key inside a JSON-encoded string value unredacted",
    ),
    BenchmarkTask(
        "defect_scrub_string_private_key_query",
        "defect: scrub_string leaves a private_key query value that scrub_payload redacts as a key",
    ),
    BenchmarkTask(
        "defect_cache_scrub_header_pair_list",
        "defect: scrub_sensitive_data leaves headers given as name and value pairs unredacted",
    ),
)
