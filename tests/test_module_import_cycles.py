from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping
from pathlib import Path

SRC_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"


def discover_modules(package_root: Path) -> dict[str, Path]:
    modules: dict[str, Path] = {}
    for path in sorted(package_root.rglob("*.py")):
        parts = list(path.relative_to(package_root.parent).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        modules[".".join(parts)] = path
    return modules


def longest_known_prefix(name: str, modules: Mapping[str, Path]) -> str | None:
    parts = name.split(".")
    while parts:
        candidate = ".".join(parts)
        if candidate in modules:
            return candidate
        parts.pop()
    return None


def _relative_base(module: str, path: Path, node: ast.ImportFrom) -> str:
    package_parts = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    kept = package_parts[: len(package_parts) - (node.level - 1)] if node.level > 1 else package_parts
    return ".".join([*kept, node.module] if node.module else kept)


def _import_from_targets(module: str, path: Path, node: ast.ImportFrom, modules: Mapping[str, Path]) -> Iterator[str]:
    base = _relative_base(module, path, node) if node.level else (node.module or "")
    package_edge = longest_known_prefix(base, modules)
    if package_edge is not None:
        yield package_edge
    for alias in node.names:
        submodule = f"{base}.{alias.name}"
        if submodule in modules:
            yield submodule


def _node_targets(module: str, path: Path, node: ast.AST, modules: Mapping[str, Path]) -> Iterator[str]:
    if isinstance(node, ast.Import):
        for alias in node.names:
            target = longest_known_prefix(alias.name, modules)
            if target is not None:
                yield target
    elif isinstance(node, ast.ImportFrom):
        yield from _import_from_targets(module, path, node, modules)


def import_edges(module: str, path: Path, modules: Mapping[str, Path]) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    targets = {target for node in ast.walk(tree) for target in _node_targets(module, path, node, modules)}
    targets.discard(module)
    return targets


class _Tarjan:
    def __init__(self, graph: Mapping[str, set[str]]) -> None:
        self.graph = graph
        self.index: dict[str, int] = {}
        self.lowlink: dict[str, int] = {}
        self.stack: list[str] = []
        self.on_stack: set[str] = set()
        self.components: list[list[str]] = []

    def _enter(self, node: str) -> None:
        self.index[node] = self.lowlink[node] = len(self.index)
        self.stack.append(node)
        self.on_stack.add(node)

    def _close(self, node: str) -> None:
        if self.lowlink[node] != self.index[node]:
            return
        component: list[str] = []
        while True:
            member = self.stack.pop()
            self.on_stack.discard(member)
            component.append(member)
            if member == node:
                break
        self.components.append(sorted(component))

    def visit(self, root: str) -> None:
        self._enter(root)
        work: list[tuple[str, Iterator[str]]] = [(root, iter(sorted(self.graph.get(root, set()))))]
        while work:
            node, successors = work[-1]
            successor = next(successors, None)
            if successor is None:
                work.pop()
                self._close(node)
                if work:
                    parent = work[-1][0]
                    self.lowlink[parent] = min(self.lowlink[parent], self.lowlink[node])
            elif successor not in self.index:
                self._enter(successor)
                work.append((successor, iter(sorted(self.graph.get(successor, set())))))
            elif successor in self.on_stack:
                self.lowlink[node] = min(self.lowlink[node], self.index[successor])


def strongly_connected_components(graph: Mapping[str, set[str]]) -> list[list[str]]:
    tarjan = _Tarjan(graph)
    for node in sorted(graph):
        if node not in tarjan.index:
            tarjan.visit(node)
    return sorted(tarjan.components)


def module_graph(package_root: Path) -> dict[str, set[str]]:
    modules = discover_modules(package_root)
    return {module: import_edges(module, path, modules) for module, path in modules.items()}


def cyclic_components(package_root: Path) -> list[list[str]]:
    return [component for component in strongly_connected_components(module_graph(package_root)) if len(component) > 1]


def _write_package(root: Path, files: Mapping[str, str]) -> Path:
    for relative, source in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    return root / "pkg"


def test_source_tree_has_no_module_level_import_cycles() -> None:
    components = cyclic_components(SRC_PACKAGE_ROOT)
    assert not components, "\n".join(" -> ".join(component) for component in components)


def test_package_import_loop_is_reported(tmp_path: Path) -> None:
    package_root = _write_package(
        tmp_path,
        {
            "pkg/__init__.py": "from pkg import sub2\n",
            "pkg/sub.py": "",
            "pkg/sub2.py": "from pkg import sub\n",
        },
    )
    assert cyclic_components(package_root) == [["pkg", "pkg.sub2"]]


def test_dotted_submodule_alias_import_is_not_an_edge_to_package(tmp_path: Path) -> None:
    package_root = _write_package(
        tmp_path,
        {
            "pkg/__init__.py": "from pkg import sub2\n",
            "pkg/sub.py": "",
            "pkg/sub2.py": "import pkg.sub as alias\n",
        },
    )
    assert module_graph(package_root)["pkg.sub2"] == {"pkg.sub"}
    assert cyclic_components(package_root) == []


def test_acyclic_tree_passes(tmp_path: Path) -> None:
    package_root = _write_package(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "import pkg.b\n",
            "pkg/b.py": "from . import c\n\n\ndef load() -> int:\n    from .c import value\n\n    return value\n",
            "pkg/c.py": "value = 1\n",
        },
    )
    graph = module_graph(package_root)
    assert graph["pkg.a"] == {"pkg.b"}
    assert graph["pkg.b"] == {"pkg", "pkg.c"}
    assert cyclic_components(package_root) == []


def test_relative_import_from_package_init_resolves_against_the_package(tmp_path: Path) -> None:
    package_root = _write_package(
        tmp_path,
        {
            "pkg/__init__.py": "from .inner import leaf\n",
            "pkg/inner/__init__.py": "from .. import top\n",
            "pkg/inner/leaf.py": "",
            "pkg/top.py": "",
        },
    )
    graph = module_graph(package_root)
    assert graph["pkg"] == {"pkg.inner", "pkg.inner.leaf"}
    assert graph["pkg.inner"] == {"pkg", "pkg.top"}
    assert cyclic_components(package_root) == [["pkg", "pkg.inner"]]
