from __future__ import annotations

from holon_coherence.benchmark.held_out_defect_tasks import DEFECT_TASKS
from holon_coherence.benchmark.pass_at_1 import BenchmarkTask

_REGRESSION_PROVENANCE: tuple[tuple[str, str], ...] = (
    ("scrub_payload_redacts_nested_auth", "#11 1acde4b"),
    ("scrub_payload_redacts_credentials_in_list", "#11 1acde4b"),
    ("scrub_payload_redacts_client_secret_and_refresh_token", "#11 1acde4b"),
    ("scrub_headers_redacts_credential", "#11 1acde4b"),
    ("cache_scrub_redacts_nested_header_keys", "#75 980da41"),
    ("inspector_url_carries_no_token", "#75 980da41"),
    ("prefill_tps_is_tokens_over_ttft", "#19 97cc295"),
    ("prefill_tps_unmeasured_without_ttft", "#19 97cc295"),
    ("tail_prefill_tps_uses_uncached_tokens", "#19 97cc295"),
    ("decode_tps_requires_streaming", "#19 97cc295"),
    ("decode_tps_streaming_window", "#19 97cc295"),
    ("decode_tps_rejects_sub_floor_window", "#19 97cc295"),
    ("positive_seconds_rejects_unusable_values", "#19 97cc295"),
    ("host_address_rejects_bridge_and_cgnat", "#6 5ed6279"),
    ("host_address_rejects_loopback_and_link_local", "#6 5ed6279"),
    ("host_address_accepts_private_lan", "#6 5ed6279"),
    ("loopback_host_covers_localhost_names", "#6 5ed6279"),
    ("cache_control_longer_ttl_precedes_shorter", "#44 e793d55"),
    ("cache_control_invalid_ttl_dropped", "#44 e793d55"),
    ("cache_control_non_ephemeral_removed", "#44 e793d55"),
    ("cache_control_capped_at_four_breakpoints", "#44 e793d55"),
    ("sse_translation_joins_split_line", "#83 9eddccd"),
    ("sse_translation_flush_emits_unterminated_line", "#83 9eddccd"),
    ("provider_resolves_anthropic_url", "#84 71d46b4"),
    ("provider_resolves_gemini_host", "#84 71d46b4"),
    ("provider_resolves_openai_compatible_url", "#84 71d46b4"),
    ("provider_resolves_by_payload_shape", "#84 71d46b4"),
    ("parse_hostname_lowercases_and_defaults_scheme", "#84 71d46b4"),
    ("json_cleaner_satisfies_context_cleaner", "#97 b1baf07"),
    ("reduction_registry_rejects_duplicate_pass", "#61 6dcb832"),
)

REGRESSION_TASKS: tuple[BenchmarkTask, ...] = tuple(
    BenchmarkTask(task_id, provenance) for task_id, provenance in _REGRESSION_PROVENANCE
)
HELD_OUT_TASKS: tuple[BenchmarkTask, ...] = REGRESSION_TASKS + DEFECT_TASKS
