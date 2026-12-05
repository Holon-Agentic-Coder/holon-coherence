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
)
