import tomllib
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

STRICT_ONLY_FLAGS = frozenset(
    {
        "disallow_any_generics",
        "disallow_subclassing_any",
        "disallow_untyped_calls",
        "disallow_untyped_defs",
        "disallow_incomplete_defs",
        "disallow_untyped_decorators",
        "warn_unused_ignores",
        "warn_return_any",
        "implicit_reexport",
        "strict_equality",
        "extra_checks",
    }
)

RELAXED_STRICT_MODULE_ALLOWANCE = frozenset(
    {
        "holon_coherence.ab_testing.turn_summary",
        "holon_coherence.benchmark.*",
        "holon_coherence.ca_generator",
        "holon_coherence.commands.agent_help",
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
        "tests.commands.test_endpoints",
        "tests.commands.test_metrics",
        "tests.proxy.test_wire_log",
        "tests.proxy.test_wire_log_store",
        "tests.test_complexity_baseline",
        "tests.test_container_web_token",
        "tests.test_hybrid_cache",
        "tests.test_mitm_addon",
        "tests.test_module_budgets",
        "tests.test_proxy_lifecycle",
        "tests.test_settings",
        "tests.test_typecheck_gate",
    }
)


@cache
def _mypy() -> dict[str, Any]:
    mypy: dict[str, Any] = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["mypy"]
    return mypy


def _relaxing_overrides() -> list[dict[str, Any]]:
    overrides: list[dict[str, Any]] = _mypy().get("overrides", [])
    return [override for override in overrides if STRICT_ONLY_FLAGS & override.keys()]


def _relaxed_modules() -> list[str]:
    modules: list[str] = []
    for override in _relaxing_overrides():
        listed = override["module"]
        modules.extend([listed] if isinstance(listed, str) else listed)
    return modules


def _module_exists(module: str) -> bool:
    relative = module.removesuffix(".*").replace(".", "/")
    candidates = (f"src/{relative}.py", f"src/{relative}", f"{relative}.py", relative)
    return any((ROOT / candidate).exists() for candidate in candidates)


def test_mypy_runs_strict() -> None:
    assert _mypy()["strict"] is True


def test_exactly_one_override_relaxes_strict_flags() -> None:
    assert len(_relaxing_overrides()) == 1


def test_relaxed_modules_are_unique() -> None:
    modules = _relaxed_modules()
    assert len(modules) == len(set(modules))


def test_relaxed_modules_never_grow() -> None:
    assert set(_relaxed_modules()) <= RELAXED_STRICT_MODULE_ALLOWANCE


def test_relaxed_modules_exist() -> None:
    assert [module for module in _relaxed_modules() if not _module_exists(module)] == []
