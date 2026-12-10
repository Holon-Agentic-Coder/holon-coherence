from __future__ import annotations

import ast
import typing
from pathlib import Path

import pytest

from holon_coherence.payload_cleaner import JSONContextCleaner
from holon_coherence.providers.anthropic import AnthropicProvider
from holon_coherence.providers.base import ContextCleaner, ProviderFormat
from holon_coherence.providers.gemini import GeminiProvider
from holon_coherence.providers.openai import OpenAIProvider
from holon_coherence.reduction_passes import ReductionContext

SRC_ROOT = Path(__file__).resolve().parents[2] / "src"
PACKAGE_NAME = "holon_coherence"
PACKAGE_ROOT = SRC_ROOT / PACKAGE_NAME
PROVIDERS_PACKAGE = f"{PACKAGE_NAME}.providers"
FORBIDDEN_MODULE = f"{PACKAGE_NAME}.payload_cleaner"
CLEANER_ATTRIBUTE_TYPES: dict[str, type] = {
    "enable_deduplication": bool,
    "enable_prompt_caching": bool,
    "max_turns": int,
    "recent_turns_to_keep": int,
}
REWIRED_MODULES = frozenset(
    {
        f"{PROVIDERS_PACKAGE}.base",
        f"{PROVIDERS_PACKAGE}.anthropic",
        f"{PROVIDERS_PACKAGE}.gemini",
        f"{PROVIDERS_PACKAGE}.openai",
        f"{PACKAGE_NAME}.reduction_passes",
    }
)


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC_ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _containing_package(path: Path) -> str:
    return ".".join(path.relative_to(SRC_ROOT).parent.parts)


def _guarded_module_paths() -> list[Path]:
    return [*sorted((PACKAGE_ROOT / "providers").rglob("*.py")), PACKAGE_ROOT / "reduction_passes.py"]


def _import_from_base(node: ast.ImportFrom, package: str) -> str:
    module_parts = node.module.split(".") if node.module else []
    if node.level == 0:
        return ".".join(module_parts)
    package_parts = package.split(".")
    anchor = package_parts[: len(package_parts) - (node.level - 1)]
    return ".".join([*anchor, *module_parts])


def _imported_names(source: str, package: str) -> set[str]:
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _import_from_base(node, package)
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)
    return imported


def _imports_payload_cleaner(source: str, package: str) -> bool:
    return any(
        name == FORBIDDEN_MODULE or name.startswith(f"{FORBIDDEN_MODULE}.") for name in _imported_names(source, package)
    )


def _explicit_import_graph() -> dict[str, set[str]]:
    modules = {_module_name(path): path for path in PACKAGE_ROOT.rglob("*.py")}
    return {
        name: (_imported_names(path.read_text(encoding="utf-8"), _containing_package(path)) & modules.keys()) - {name}
        for name, path in modules.items()
    }


def _reachable(graph: dict[str, set[str]], start: str) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        for target in graph.get(stack.pop(), ()):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def _is_cleaner_reference(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "cleaner") or (
        isinstance(node, ast.Attribute) and node.attr == "cleaner"
    )


def _cleaner_attributes_read(source: str) -> set[str]:
    read: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and _is_cleaner_reference(node.value):
            read.add(node.attr)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and _is_cleaner_reference(node.args[0])
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            read.add(node.args[1].value)
    return read


def test_guard_covers_every_rewired_module() -> None:
    assert {_module_name(path) for path in _guarded_module_paths()} >= REWIRED_MODULES


@pytest.mark.parametrize("module_path", _guarded_module_paths(), ids=_module_name)
def test_guarded_module_does_not_import_payload_cleaner(module_path: Path) -> None:
    source = module_path.read_text(encoding="utf-8")
    assert not _imports_payload_cleaner(source, _containing_package(module_path))


def test_payload_cleaner_is_statically_unreachable_from_guarded_modules() -> None:
    graph = _explicit_import_graph()
    assert f"{PROVIDERS_PACKAGE}.registry" in _reachable(graph, FORBIDDEN_MODULE)
    guarded = {_module_name(path) for path in _guarded_module_paths()}
    assert {name for name in guarded if FORBIDDEN_MODULE in _reachable(graph, name)} == set()


@pytest.mark.parametrize(
    ("source", "package"),
    [
        ("from holon_coherence.payload_cleaner import JSONContextCleaner\n", PROVIDERS_PACKAGE),
        (
            "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n"
            "    from holon_coherence.payload_cleaner import JSONContextCleaner\n",
            PROVIDERS_PACKAGE,
        ),
        ("def load() -> None:\n    import holon_coherence.payload_cleaner as cleaner_module\n", PROVIDERS_PACKAGE),
        ("from holon_coherence import payload_cleaner\n", PROVIDERS_PACKAGE),
        ("from .. import payload_cleaner\n", PROVIDERS_PACKAGE),
        ("from ..payload_cleaner import JSONContextCleaner\n", PROVIDERS_PACKAGE),
        ("from .payload_cleaner import JSONContextCleaner\n", PACKAGE_NAME),
        ("from . import payload_cleaner\n", PACKAGE_NAME),
    ],
)
def test_import_detector_flags_every_payload_cleaner_import_form(source: str, package: str) -> None:
    assert _imports_payload_cleaner(source, package)


@pytest.mark.parametrize(
    ("source", "package"),
    [
        ("from holon_coherence.providers.base import ContextCleaner\n", PROVIDERS_PACKAGE),
        ("from holon_coherence.payload_cleaner_extras import helper\n", PROVIDERS_PACKAGE),
        ("from .payload_cleaner import helper\n", PROVIDERS_PACKAGE),
        ('LOGGER_NAME = "holon_coherence.payload_cleaner"\n', PROVIDERS_PACKAGE),
    ],
)
def test_import_detector_ignores_unrelated_sources(source: str, package: str) -> None:
    assert not _imports_payload_cleaner(source, package)


def test_context_cleaner_protocol_declares_exactly_the_attributes_consumers_read() -> None:
    assert typing.is_protocol(ContextCleaner)
    assert typing.get_protocol_members(ContextCleaner) == frozenset(CLEANER_ATTRIBUTE_TYPES)
    assert typing.get_type_hints(ContextCleaner) == CLEANER_ATTRIBUTE_TYPES
    read: set[str] = set()
    for module_path in _guarded_module_paths():
        read |= _cleaner_attributes_read(module_path.read_text(encoding="utf-8"))
    assert read == set(CLEANER_ATTRIBUTE_TYPES)


def test_json_context_cleaner_satisfies_context_cleaner_structurally() -> None:
    declared = typing.get_type_hints(JSONContextCleaner)
    assert {name: declared.get(name) for name in CLEANER_ATTRIBUTE_TYPES} == CLEANER_ATTRIBUTE_TYPES
    cleaner = JSONContextCleaner()
    assert {name: type(getattr(cleaner, name)) for name in CLEANER_ATTRIBUTE_TYPES} == CLEANER_ATTRIBUTE_TYPES


@pytest.mark.parametrize("provider_class", [ProviderFormat, AnthropicProvider, GeminiProvider, OpenAIProvider])
def test_provider_clean_types_cleaner_with_protocol(provider_class: type[ProviderFormat]) -> None:
    assert typing.get_type_hints(provider_class.clean)["cleaner"] is ContextCleaner


def test_reduction_context_types_cleaner_with_protocol() -> None:
    assert typing.get_type_hints(ReductionContext)["cleaner"] is ContextCleaner
