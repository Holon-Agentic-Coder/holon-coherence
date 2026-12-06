from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_ROOTS = (REPO_ROOT / "src", REPO_ROOT / "scripts")


class _UnannotatedScanner(ast.NodeVisitor):
    def __init__(self, label: str) -> None:
        self.label = label
        self.scope: list[str] = []
        self.unannotated: list[str] = []

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if node.returns is None:
            self.unannotated.append(f"{self.label}:{'.'.join([*self.scope, node.name])}:{node.lineno}")
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)


def _unannotated(source: str, label: str) -> list[str]:
    scanner = _UnannotatedScanner(label)
    scanner.visit(ast.parse(source))
    return scanner.unannotated


def test_every_production_function_has_a_return_annotation() -> None:
    found = [
        entry
        for py_file in sorted(path for root in SCAN_ROOTS for path in root.rglob("*.py"))
        for entry in _unannotated(py_file.read_text(encoding="utf-8"), py_file.relative_to(REPO_ROOT).as_posix())
    ]
    assert found == []


def test_unannotated_synthetic_function_is_reported() -> None:
    source = (
        "def f(x: int):\n    return x\nclass C:\n    async def run(self):\n        return None\ndef g() -> None: ...\n"
    )
    assert _unannotated(source, "m.py") == ["m.py:f:1", "m.py:C.run:4"]
