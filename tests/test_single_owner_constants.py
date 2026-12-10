from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "holon_coherence"
CONSTANT_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
ALLOWED_DUPLICATES = {"REDACTED": "held-out benchmark handlers are self-contained"}


def _is_literal(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _is_literal(node.operand)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_literal(element) for element in node.elts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "frozenset":
        return len(node.args) == 1 and not node.keywords and _is_literal(node.args[0])
    return False


def _literal_constants(tree: ast.Module) -> Iterator[str]:
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and _is_literal(statement.value):
            targets = [target.id for target in statement.targets if isinstance(target, ast.Name)]
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None and _is_literal(statement.value):
            targets = [statement.target.id] if isinstance(statement.target, ast.Name) else []
        else:
            continue
        yield from (name for name in targets if CONSTANT_NAME.match(name))


def _definitions() -> dict[str, list[str]]:
    owners: dict[str, set[str]] = {}
    for path in SRC_ROOT.rglob("*.py"):
        module = path.relative_to(SRC_ROOT).as_posix()
        for name in _literal_constants(ast.parse(path.read_text(encoding="utf-8"))):
            owners.setdefault(name, set()).add(module)
    return {name: sorted(modules) for name, modules in owners.items()}


def test_each_literal_constant_has_one_owning_module() -> None:
    duplicates = {
        name: modules for name, modules in _definitions().items() if len(modules) > 1 and name not in ALLOWED_DUPLICATES
    }
    assert duplicates == {}


def test_allowed_duplicates_are_still_duplicated() -> None:
    definitions = _definitions()
    stale = [name for name in ALLOWED_DUPLICATES if len(definitions.get(name, [])) < 2]
    assert stale == []


def test_scan_sees_annotated_and_private_constants() -> None:
    tree = ast.parse("A: int = 1\n_B = 'x'\nlower = 2\nC = OTHER\nD = frozenset({-1, 2})\nE: str\n")
    assert set(_literal_constants(tree)) == {"A", "_B", "D"}
