from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_ROOTS = (REPO_ROOT / "src", REPO_ROOT / "scripts")

ALLOWED_ENTRY_POINTS = frozenset({"holon_coherence.cli:main"})
SYS_EXIT_ALLOWANCE: dict[str, int] = {"holon_coherence.commands.start:_resolve_start_local_llm": 2}


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "__main__"
    )


class _ExitScanner(ast.NodeVisitor):
    def __init__(self, module: str, exempt_main_guard: bool) -> None:
        self.module = module
        self.exempt_main_guard = exempt_main_guard
        self.scope: list[str] = []
        self.exit_aliases: set[str] = set()
        self.in_main_guard = False
        self.counts: dict[str, int] = {}

    def _visit_named_scope(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_named_scope(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_named_scope(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_named_scope(node)

    def visit_If(self, node: ast.If) -> None:
        if self.scope or not self.exempt_main_guard or not _is_main_guard(node):
            self.generic_visit(node)
            return
        self.in_main_guard = True
        for stmt in node.body:
            self.visit(stmt)
        self.in_main_guard = False
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "sys":
            self.exit_aliases.update(alias.asname or alias.name for alias in node.names if alias.name == "exit")

    def _record(self) -> None:
        if self.in_main_guard:
            return
        key = f"{self.module}:{'.'.join(self.scope) or '<module>'}"
        self.counts[key] = self.counts.get(key, 0) + 1

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        is_sys_exit = (
            isinstance(func, ast.Attribute)
            and func.attr == "exit"
            and isinstance(func.value, ast.Name)
            and func.value.id == "sys"
        )
        if is_sys_exit or (isinstance(func, ast.Name) and func.id in self.exit_aliases):
            self._record()
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        if isinstance(exc, ast.Name) and exc.id == "SystemExit":
            self._record()
        self.generic_visit(node)


def _module_name(rel_path: str) -> str:
    parts = list(Path(rel_path).with_suffix("").parts)
    if parts[0] == "src":
        parts = parts[1:]
    if len(parts) > 1 and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _scan_exits(module: str, source: str) -> dict[str, int]:
    exempt_main_guard = module.startswith("scripts.") or module.endswith(".__main__")
    scanner = _ExitScanner(module, exempt_main_guard=exempt_main_guard)
    scanner.visit(ast.parse(source))
    return scanner.counts


def _iter_scanned_sources(roots: tuple[Path, ...] = SCAN_ROOTS) -> Iterator[tuple[str, str]]:
    for py_file in sorted(path for root in roots for path in root.rglob("*.py")):
        yield py_file.relative_to(REPO_ROOT).as_posix(), py_file.read_text(encoding="utf-8")


def _repo_exit_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for rel_path, source in _iter_scanned_sources():
        counts.update(_scan_exits(_module_name(rel_path), source))
    return counts


def _violations(counts: dict[str, int], allowance: dict[str, int]) -> list[str]:
    violations = []
    for key, count in sorted(counts.items()):
        if key in ALLOWED_ENTRY_POINTS:
            continue
        if key not in allowance:
            violations.append(f"{key}: {count} new sys.exit/SystemExit site(s); raise CommandExit instead")
        elif count > allowance[key]:
            violations.append(f"{key}: {count} exceeds allowance {allowance[key]}")
    for key, allowed in sorted(allowance.items()):
        actual = counts.get(key, 0)
        if actual < allowed:
            violations.append(f"{key}: allowance {allowed} is stale, lower it to {actual}")
    return violations


def test_production_sys_exit_matches_exact_allowance() -> None:
    counts = _repo_exit_counts()
    assert counts.get("holon_coherence.cli:main", 0) >= 1
    assert _violations(counts, SYS_EXIT_ALLOWANCE) == []


def test_new_call_site_fails() -> None:
    counts = _scan_exits("holon_coherence.helper", "import sys\ndef helper() -> None:\n    sys.exit(1)\n")
    assert _violations(counts, {}) == [
        "holon_coherence.helper:helper: 1 new sys.exit/SystemExit site(s); raise CommandExit instead"
    ]


def test_count_above_allowance_fails() -> None:
    source = "import sys\ndef f() -> None:\n    sys.exit(1)\n    sys.exit(2)\n    sys.exit(3)\n"
    counts = _scan_exits("pkg.mod", source)
    assert _violations(counts, {"pkg.mod:f": 2}) == ["pkg.mod:f: 3 exceeds allowance 2"]


def test_stale_allowance_entry_fails() -> None:
    assert _violations({}, {"pkg.mod:gone": 1}) == ["pkg.mod:gone: allowance 1 is stale, lower it to 0"]


def test_raise_system_exit_and_from_import_alias_count() -> None:
    source = (
        "from sys import exit as quit_now\n"
        "class C:\n"
        "    def m(self) -> None:\n"
        "        raise SystemExit(2)\n"
        "    def n(self) -> None:\n"
        "        raise SystemExit\n"
        "def f() -> None:\n"
        "    quit_now(1)\n"
    )
    assert _scan_exits("pkg.mod", source) == {"pkg.mod:C.m": 1, "pkg.mod:C.n": 1, "pkg.mod:f": 1}


def test_scripts_main_guard_is_allowed() -> None:
    source = (
        "import sys\n"
        "def main() -> None:\n"
        "    if __name__ == '__main__':\n"
        "        sys.exit(1)\n"
        "if __name__ == '__main__':\n"
        "    sys.exit(main())\n"
    )
    assert _scan_exits("scripts.tool", source) == {"scripts.tool:main": 1}
    assert _scan_exits("holon_coherence.tool", source) == {
        "holon_coherence.tool:main": 1,
        "holon_coherence.tool:<module>": 1,
    }


def test_package_main_module_guard_is_allowed() -> None:
    source = "def main() -> int:\n    return 0\nif __name__ == '__main__':\n    raise SystemExit(main())\n"
    assert _scan_exits("holon_coherence.benchmark.__main__", source) == {}


def test_non_equality_main_guard_is_not_exempted() -> None:
    source = "import sys\nif __name__ != '__main__':\n    sys.exit(1)\n"
    assert _scan_exits("scripts.tool", source) == {"scripts.tool:<module>": 1}
    assert _scan_exits("holon_coherence.benchmark.__main__", source) == {
        "holon_coherence.benchmark.__main__:<module>": 1
    }


def test_string_literal_is_not_counted() -> None:
    source = 'SCRIPT = "import sys\\nsys.exit(1)\\n"\ndef f() -> str:\n    return "raise SystemExit(2)"\n'
    assert _scan_exits("pkg.mod", source) == {}
