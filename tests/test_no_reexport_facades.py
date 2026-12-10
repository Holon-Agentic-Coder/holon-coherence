from __future__ import annotations

import ast
import enum
from collections.abc import Iterable, Iterator, Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
PACKAGE_ROOT = "holon_coherence"


class Reason(enum.Enum):
    PACKAGE_ROOT_PUBLIC_API = "lazy package-root public API"
    UNDER_CONCURRENT_CHANGE = "module under concurrent change in open work"
    BUDGET_OVERRIDE_PINNED = "module path pinned by its budget override"
    IMPORTED_BY_HELD_FILE = "imported through this module by a file under concurrent change"


_HELD = Reason.IMPORTED_BY_HELD_FILE


def _names(module: str, *names: str) -> dict[tuple[str, str], Reason]:
    return {(module, name): _HELD for name in names}


# why: held entries go once the open work holding their importers merges and imports from the owners.
MODULE_ALLOWANCE: Mapping[str, Reason] = MappingProxyType(
    {
        PACKAGE_ROOT: Reason.PACKAGE_ROOT_PUBLIC_API,
        "holon_coherence.commands.ab_test": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.commands.metrics": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.commands.start": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.container.lifecycle": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.mitm_addon": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.providers.translation": Reason.BUDGET_OVERRIDE_PINNED,
        "holon_coherence.proxy.addon": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.proxy.scrubbing": Reason.UNDER_CONCURRENT_CHANGE,
        "holon_coherence.proxy.steps": Reason.UNDER_CONCURRENT_CHANGE,
    }
)

NAME_ALLOWANCE: Mapping[tuple[str, str], Reason] = MappingProxyType(
    _names(
        "holon_coherence.ab_testing.evaluation",
        "ABComparisonScorecard",
        "ABRunConfig",
        "ABTurnMetrics",
        "AbEvaluation",
        "AbRun",
        "_check_structural_parity",
        "evaluate_offline_ab_run",
        "evaluate_runs",
        "load_trace_transactions",
        "load_transactions_from_path",
    )
    | _names("holon_coherence.cli", "_CONTAINER_GATEWAY_PROBE", "is_in_container")
    | _names(
        "holon_coherence.commands.docker_ops",
        "WEB_PASSWORD_ENV_VAR",
        "get_container_mapped_port",
        "get_container_name",
        "get_container_web_token",
        "is_container_running",
    )
    | _names(
        "holon_coherence.parsers",
        "TokenCounts",
        "estimate_chars",
        "extract_detailed_token_counts",
        "extract_sse_cache_read_tokens",
        "extract_sse_content",
        "extract_sse_token_counts",
        "extract_token_counts",
        "find_nested_key",
        "safe_int",
    )
    | _names("holon_coherence.parsers.tokens", "estimate_chars", "safe_int")
    | _names("holon_coherence.providers", "resolve_provider")
    | _names(
        "holon_coherence.proxy.translation.gemini_openai",
        "translate_gemini_to_openai_request",
        "translate_openai_sse_chunk_to_gemini",
        "translate_openai_to_gemini_response",
    )
)

INIT_IMPORT_ALLOWANCE: Mapping[str, Reason] = MappingProxyType(
    {
        PACKAGE_ROOT: Reason.PACKAGE_ROOT_PUBLIC_API,
        "holon_coherence.parsers": _HELD,
        "holon_coherence.providers": _HELD,
        "holon_coherence.proxy.steps": Reason.UNDER_CONCURRENT_CHANGE,
    }
)


def _bound_targets(target: ast.expr) -> Iterator[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, ast.Starred):
        yield from _bound_targets(target.value)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _bound_targets(element)


def _statement_bindings(statement: ast.stmt) -> Iterator[str]:
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        yield statement.name
    elif isinstance(statement, ast.Assign):
        for target in statement.targets:
            yield from _bound_targets(target)
    elif isinstance(statement, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
        yield from _bound_targets(statement.target)
    elif isinstance(statement, ast.TypeAlias):
        yield from _bound_targets(statement.name)
    elif isinstance(statement, (ast.With, ast.AsyncWith)):
        for item in statement.items:
            if item.optional_vars is not None:
                yield from _bound_targets(item.optional_vars)


def _top_level_statements(body: Iterable[ast.stmt]) -> Iterator[ast.stmt]:
    for statement in body:
        yield statement
        if isinstance(statement, ast.Try):
            nested = [*statement.body, *statement.orelse, *statement.finalbody]
            nested += [inner for handler in statement.handlers for inner in handler.body]
            yield from _top_level_statements(nested)
        elif isinstance(statement, (ast.If, ast.For, ast.AsyncFor)):
            yield from _top_level_statements([*statement.body, *statement.orelse])
        elif isinstance(statement, (ast.With, ast.AsyncWith)):
            yield from _top_level_statements(statement.body)


def defined_names(module_ast: ast.Module, submodules: frozenset[str]) -> frozenset[str]:
    bound = {name for statement in _top_level_statements(module_ast.body) for name in _statement_bindings(statement)}
    return frozenset(bound | submodules)


def exported_names(module_ast: ast.Module) -> tuple[str, ...]:
    for statement in module_ast.body:
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
            continue
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        named_all = any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets)
        if named_all and isinstance(statement.value, (ast.List, ast.Tuple)):
            elements = statement.value.elts
            return tuple(
                item.value for item in elements if isinstance(item, ast.Constant) and isinstance(item.value, str)
            )
    return ()


def reexported_names(module_ast: ast.Module, submodules: frozenset[str]) -> frozenset[str]:
    return frozenset(exported_names(module_ast)) - defined_names(module_ast, submodules)


def package_init_imports(init_ast: ast.Module) -> tuple[ast.stmt, ...]:
    return tuple(
        node
        for node in ast.walk(init_ast)
        if isinstance(node, ast.Import) or (isinstance(node, ast.ImportFrom) and node.module != "__future__")
    )


def has_module_getattr(module_ast: ast.Module) -> bool:
    return any(
        isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "__getattr__"
        for statement in _top_level_statements(module_ast.body)
    )


def _module_name(path: Path) -> str:
    parts = path.relative_to(PACKAGE_DIR.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _submodules(path: Path) -> frozenset[str]:
    if path.name != "__init__.py":
        return frozenset()
    package = path.parent
    modules = {child.stem for child in package.glob("*.py") if child.name != "__init__.py"}
    packages = {child.name for child in package.iterdir() if (child / "__init__.py").is_file()}
    return frozenset(modules | packages)


@cache
def _scanned_modules() -> Mapping[str, tuple[Path, ast.Module]]:
    return MappingProxyType(
        {
            _module_name(path): (path, ast.parse(path.read_text(encoding="utf-8")))
            for path in sorted(PACKAGE_DIR.rglob("*.py"))
        }
    )


def _reexports(module: str) -> frozenset[str]:
    path, tree = _scanned_modules()[module]
    return reexported_names(tree, _submodules(path))


def test_all_lists_only_defined_names_outside_allowance() -> None:
    offenders = [
        f"{module} re-exports {name}"
        for module in _scanned_modules()
        if module not in MODULE_ALLOWANCE
        for name in sorted(_reexports(module))
        if (module, name) not in NAME_ALLOWANCE
    ]
    assert not offenders, "Import these names from their owners instead:\n" + "\n".join(offenders)


def test_allowance_entries_are_live_reexports() -> None:
    modules = _scanned_modules()
    stale = [f"{module}: no longer re-exports anything" for module in MODULE_ALLOWANCE if not _reexports(module)]
    stale += [
        f"{module}: {name} is no longer a re-export"
        for module, name in NAME_ALLOWANCE
        if module in MODULE_ALLOWANCE or name not in _reexports(module)
    ]
    stale += [
        f"{module}: package __init__ no longer imports anything"
        for module in INIT_IMPORT_ALLOWANCE
        if modules[module][0].name != "__init__.py" or not package_init_imports(modules[module][1])
    ]
    assert not stale, "Remove stale allowance entries:\n" + "\n".join(stale)


def test_allowance_reasons_are_from_closed_set() -> None:
    reasons = [*MODULE_ALLOWANCE.values(), *NAME_ALLOWANCE.values(), *INIT_IMPORT_ALLOWANCE.values()]
    assert all(isinstance(reason, Reason) for reason in reasons)
    assert {reason.name for reason in Reason} == {
        "PACKAGE_ROOT_PUBLIC_API",
        "UNDER_CONCURRENT_CHANGE",
        "BUDGET_OVERRIDE_PINNED",
        "IMPORTED_BY_HELD_FILE",
    }


def test_package_inits_import_nothing_outside_allowance() -> None:
    offenders = [
        f"{module} imports on line {node.lineno}"
        for module, (path, tree) in _scanned_modules().items()
        if path.name == "__init__.py" and module not in INIT_IMPORT_ALLOWANCE
        for node in package_init_imports(tree)
    ]
    assert not offenders, "Package __init__ modules must stay empty:\n" + "\n".join(offenders)


def test_only_package_root_defines_module_getattr() -> None:
    modules = _scanned_modules()
    offenders = [module for module, (_, tree) in modules.items() if module != PACKAGE_ROOT and has_module_getattr(tree)]
    assert not offenders, f"Module-level __getattr__ hides the owner of a name: {offenders}"


def test_scanner_tells_defined_from_imported_names() -> None:
    tree = ast.parse(
        "from __future__ import annotations\n"
        "from a import b\n"
        "import c\n"
        "def f(): pass\n"
        "class C: pass\n"
        "X = 1\n"
        "Y: int = 2\n"
        "__all__ = ['f', 'b', 'sub']\n"
    )

    defined = defined_names(tree, frozenset({"sub"}))

    assert {"f", "C", "X", "Y", "sub"} <= defined
    assert not {"b", "c", "annotations"} & defined
    assert reexported_names(tree, frozenset({"sub"})) == {"b"}
    assert len(package_init_imports(tree)) == 2
    assert not has_module_getattr(tree)
    assert has_module_getattr(ast.parse("def __getattr__(name): pass\n"))
