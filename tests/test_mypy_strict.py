import tomllib
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

RELAXED_STRICT_MODULE_ALLOWANCE: frozenset[str] = frozenset(
    {
        "holon_coherence.ab_testing.turn_summary",
        "holon_coherence.benchmark.*",
        "holon_coherence.ca_generator",
        "holon_coherence.commands.agent_help",
        "holon_coherence.commands.agent_profiles",
        "holon_coherence.commands.agents",
        "holon_coherence.commands.ca",
        "holon_coherence.commands.endpoints",
        "holon_coherence.commands.metrics",
        "holon_coherence.commands.runner",
        "holon_coherence.commands.web_token",
        "holon_coherence.container.docker_probe",
        "holon_coherence.container.docker_run_args",
        "holon_coherence.container.lifecycle",
        "holon_coherence.container.web_token",
        "holon_coherence.file_modes",
        "holon_coherence.hybrid_cache",
        "holon_coherence.metrics_math",
        "holon_coherence.mitm_addon",
        "holon_coherence.payload_cleaner",
        "holon_coherence.providers._common",
        "holon_coherence.providers.anthropic",
        "holon_coherence.providers.anthropic_history",
        "holon_coherence.providers.gemini",
        "holon_coherence.providers.gemini_history",
        "holon_coherence.providers.openai",
        "holon_coherence.providers.openai_history",
        "holon_coherence.providers.translation_sse",
        "holon_coherence.proxy.scrubbing",
        "holon_coherence.proxy.steps.clean_payload",
        "holon_coherence.proxy.wire_log",
        "holon_coherence.proxy.wire_log_store",
        "holon_coherence.settings",
        "scripts.check_ledger_rows_append_only",
        "tests.commands.test_agent_profiles",
        "tests.commands.test_endpoints",
        "tests.commands.test_metrics",
        "tests.proxy.test_wire_log",
        "tests.proxy.test_wire_log_store",
        "tests.test_complexity_baseline",
        "tests.test_container_web_token",
        "tests.test_hybrid_cache",
        "tests.test_ledger_rows_append_only_diff",
        "tests.test_mitm_addon",
        "tests.test_module_budgets",
        "tests.test_promote_ledger_workflow",
        "tests.test_proxy_lifecycle",
        "tests.test_settings",
        "tests.test_single_owner_constants",
        "tests.test_typecheck_gate",
    }
)

STRICT_ONLY_FLAGS: dict[str, bool] = {
    "disallow_any_generics": False,
    "disallow_subclassing_any": False,
    "disallow_untyped_calls": False,
    "disallow_untyped_defs": False,
    "disallow_incomplete_defs": False,
    "disallow_untyped_decorators": False,
    "warn_unused_ignores": False,
    "warn_return_any": False,
    "implicit_reexport": True,
    "strict_equality": False,
    "extra_checks": False,
}


@cache
def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _mypy() -> dict[str, Any]:
    mypy: dict[str, Any] = _pyproject()["tool"]["mypy"]
    return mypy


def _override_modules() -> list[str]:
    modules: list[str] = _mypy()["overrides"][0]["module"]
    return modules


def test_mypy_runs_strict() -> None:
    assert _mypy()["strict"] is True


def test_exactly_one_override_relaxes_strict_only_flags() -> None:
    overrides = _mypy()["overrides"]
    assert len(overrides) == 1
    assert {k: v for k, v in overrides[0].items() if k != "module"} == STRICT_ONLY_FLAGS


def test_override_modules_are_unique() -> None:
    modules = _override_modules()
    assert len(modules) == len(set(modules))


def test_override_modules_only_shrink() -> None:
    assert set(_override_modules()) <= RELAXED_STRICT_MODULE_ALLOWANCE
