from __future__ import annotations

import ast
import enum
from collections.abc import Iterable, Iterator, Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
REPO_DIR = PACKAGE_DIR.parents[1]
PACKAGE_ROOT = "holon_coherence"


class Reason(enum.Enum):
    PACKAGE_ROOT_PUBLIC_API = "lazy package-root public API"
    BUDGET_OVERRIDE_PINNED = "module path pinned by its budget override"
    MAINTAINER_RESERVED = "maintainer-reserved file reads the name through this path"
    MITMPROXY_SCRIPT_ENTRY = "mitmproxy reads addons from the script it loads"
    BUILDS_OWN_STEP_PIPELINES = "package imports the steps it composes into pipelines"


MODULE_ALLOWANCE: Mapping[str, Reason] = MappingProxyType(
    {
        PACKAGE_ROOT: Reason.PACKAGE_ROOT_PUBLIC_API,
        "holon_coherence.ab_testing.evaluation": Reason.BUDGET_OVERRIDE_PINNED,
        "holon_coherence.providers.translation": Reason.BUDGET_OVERRIDE_PINNED,
        "holon_coherence.proxy.scrubbing": Reason.MAINTAINER_RESERVED,
    }
)

NAME_ALLOWANCE: Mapping[tuple[str, str], Reason] = MappingProxyType(
    {
        ("holon_coherence.providers", "resolve_provider"): Reason.MAINTAINER_RESERVED,
        ("holon_coherence.mitm_addon", "addons"): Reason.MITMPROXY_SCRIPT_ENTRY,
    }
)

INIT_IMPORT_ALLOWANCE: Mapping[str, Reason] = MappingProxyType(
    {
        PACKAGE_ROOT: Reason.PACKAGE_ROOT_PUBLIC_API,
        "holon_coherence.providers": Reason.MAINTAINER_RESERVED,
        "holon_coherence.proxy.steps": Reason.BUILDS_OWN_STEP_PIPELINES,
    }
)

THROUGH_IMPORT_ALLOWANCE: Mapping[str, Reason] = MappingProxyType(
    {
        "src/holon_coherence/hybrid_cache.py": Reason.MAINTAINER_RESERVED,
        "tests/proxy/test_scrubbing.py": Reason.MAINTAINER_RESERVED,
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


def importable_names(module_ast: ast.Module, submodules: frozenset[str], is_package_root: bool) -> frozenset[str]:
    lazy = frozenset(exported_names(module_ast)) if is_package_root else frozenset()
    return defined_names(module_ast, submodules) | lazy


def resolve_import_module(node: ast.ImportFrom, importer: str, is_package: bool) -> str | None:
    if not node.level:
        return node.module
    package = importer.split(".") if is_package else importer.split(".")[:-1]
    if node.level > len(package):
        return None
    parts = package[: len(package) - node.level + 1] + ([node.module] if node.module else [])
    return ".".join(parts) or None


def through_imports(
    tree: ast.Module, importer: str, is_package: bool, importable: Mapping[str, frozenset[str]]
) -> Iterator[tuple[int, str, str]]:
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        module = resolve_import_module(node, importer, is_package)
        if module is None or module not in importable:
            continue
        for alias in node.names:
            if alias.name != "*" and alias.name not in importable[module]:
                yield node.lineno, module, alias.name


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


@cache
def _importable() -> Mapping[str, frozenset[str]]:
    return MappingProxyType(
        {
            module: importable_names(tree, _submodules(path), module == PACKAGE_ROOT)
            for module, (path, tree) in _scanned_modules().items()
        }
    )


def _importer_name(path: Path) -> tuple[str, bool]:
    base = PACKAGE_DIR.parent if path.is_relative_to(PACKAGE_DIR) else REPO_DIR
    parts = path.relative_to(base).with_suffix("").parts
    is_package = parts[-1] == "__init__"
    return ".".join(parts[:-1] if is_package else parts), is_package


@cache
def _through_imports() -> Mapping[str, tuple[tuple[int, str, str], ...]]:
    paths = sorted([*PACKAGE_DIR.rglob("*.py"), *(REPO_DIR / "tests").rglob("*.py")])
    found = {
        path.relative_to(REPO_DIR).as_posix(): tuple(
            through_imports(ast.parse(path.read_text(encoding="utf-8")), *_importer_name(path), _importable())
        )
        for path in paths
    }
    return MappingProxyType({file: hits for file, hits in found.items() if hits})


def _import_source(module: str, name: str) -> tuple[str, str] | None:
    path, tree = _scanned_modules()[module]
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = resolve_import_module(node, module, path.name == "__init__.py")
            for alias in node.names:
                if source is not None and (alias.asname or alias.name) == name:
                    return source, alias.name
    return None


def owner_of(module: str, name: str) -> str:
    while module in _importable() and name not in _importable()[module]:
        source = _import_source(module, name)
        if source is None:
            break
        module, name = source
    return module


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
    stale += [
        f"{file}: no longer imports through a module"
        for file in THROUGH_IMPORT_ALLOWANCE
        if file not in _through_imports()
    ]
    assert not stale, "Remove stale allowance entries:\n" + "\n".join(stale)


def test_allowance_reasons_are_from_closed_set() -> None:
    reasons = [
        *MODULE_ALLOWANCE.values(),
        *NAME_ALLOWANCE.values(),
        *INIT_IMPORT_ALLOWANCE.values(),
        *THROUGH_IMPORT_ALLOWANCE.values(),
    ]
    assert all(isinstance(reason, Reason) for reason in reasons)
    assert {reason.name for reason in Reason} == {
        "PACKAGE_ROOT_PUBLIC_API",
        "BUDGET_OVERRIDE_PINNED",
        "MAINTAINER_RESERVED",
        "MITMPROXY_SCRIPT_ENTRY",
        "BUILDS_OWN_STEP_PIPELINES",
    }


def test_no_through_imports_outside_allowance() -> None:
    offenders = [
        f"{file}:{line} imports {name} from {module}; import it from {owner_of(module, name)}"
        for file, hits in _through_imports().items()
        if file not in THROUGH_IMPORT_ALLOWANCE
        for line, module, name in hits
    ]
    assert not offenders, "Import names from the module that defines them:\n" + "\n".join(offenders)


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


def test_through_import_resolver_handles_absolute_and_relative_imports() -> None:
    importable = {
        "pkg": frozenset({"a", "b", "sub"}),
        "pkg.a": frozenset({"x"}),
        "pkg.b": frozenset({"y"}),
        "pkg.sub": frozenset({"c"}),
        "pkg.sub.c": frozenset({"z"}),
    }

    def hits(source: str, importer: str, is_package: bool = False) -> list[tuple[int, str, str]]:
        return list(through_imports(ast.parse(source), importer, is_package, importable))

    assert hits("from pkg.b import x\n", "tests.t") == [(1, "pkg.b", "x")]
    assert hits("from pkg.a import x\nfrom pkg import a, sub\nfrom other import x\n", "tests.t") == []
    assert hits("from .a import x\n", "pkg.b") == []
    assert hits("from .b import x\n", "pkg.a") == [(1, "pkg.b", "x")]
    assert hits("from ..a import x\nfrom ..b import x\n", "pkg.sub.c") == [(2, "pkg.b", "x")]
    assert hits("from . import c\nfrom .. import a\n", "pkg.sub", is_package=True) == []
    assert hits("def f():\n    from pkg.b import x\n", "tests.t") == [(2, "pkg.b", "x")]
    assert resolve_import_module(ast.ImportFrom(module="a", names=[], level=4), "pkg.sub.c", False) is None
    assert resolve_import_module(ast.ImportFrom(module="a", names=[], level=3), "pkg.sub.c", False) is None
    assert resolve_import_module(ast.ImportFrom(module="a", names=[], level=2), "pkg.sub.c", False) == "pkg.a"


def test_package_root_lazy_names_are_importable() -> None:
    lazy_root = ast.parse("__all__ = ['Lazy']\ndef __getattr__(name): pass\n")

    assert "Lazy" in importable_names(lazy_root, frozenset(), is_package_root=True)
    assert "Lazy" not in importable_names(lazy_root, frozenset(), is_package_root=False)
    assert "MITMProxyInterceptor" in _importable()[PACKAGE_ROOT]
