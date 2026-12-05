from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_ROOTS = (REPO_ROOT / "src" / "holon_coherence", REPO_ROOT / "scripts")

MAX_FUNCTION_COMPLEXITY = 14

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _match_increment(node: ast.Match) -> int:
    has_default = any(getattr(case.pattern, "pattern", False) is None for case in node.cases)
    return max(0, len(node.cases) - has_default)


NODE_INCREMENTS: dict[type[ast.AST], Callable[[Any], int]] = {
    ast.If: lambda node: 1,
    ast.IfExp: lambda node: 1,
    ast.For: lambda node: 1 + bool(node.orelse),
    ast.AsyncFor: lambda node: 1 + bool(node.orelse),
    ast.While: lambda node: 1 + bool(node.orelse),
    ast.Try: lambda node: len(node.handlers) + bool(node.orelse),
    ast.TryStar: lambda node: len(node.handlers) + bool(node.orelse),
    ast.BoolOp: lambda node: len(node.values) - 1,
    ast.comprehension: lambda node: 1 + len(node.ifs),
    ast.Match: _match_increment,
}


def cyclomatic_complexity(func: FunctionNode) -> int:
    score = 1
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, SCOPE_NODES):
            continue
        if isinstance(node, ast.Assert):
            score += 1
            continue
        increment = NODE_INCREMENTS.get(type(node))
        score += increment(node) if increment else 0
        stack.extend(ast.iter_child_nodes(node))
    return score


def _iter_functions(node: ast.AST, prefix: str) -> list[tuple[str, FunctionNode]]:
    found: list[tuple[str, FunctionNode]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = f"{prefix}{child.name}"
            found.append((qualname, child))
            found.extend(_iter_functions(child, f"{qualname}.<locals>."))
        elif isinstance(child, ast.ClassDef):
            found.extend(_iter_functions(child, f"{prefix}{child.name}."))
        else:
            found.extend(_iter_functions(child, prefix))
    return found


def iter_function_scores(root: Path, repo_root: Path) -> list[tuple[str, int, str, int]]:
    scores: list[tuple[str, int, str, int]] = []
    for py_file in sorted(root.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel_path = py_file.relative_to(repo_root).as_posix()
        for qualname, func in _iter_functions(tree, ""):
            scores.append((rel_path, func.lineno, qualname, cyclomatic_complexity(func)))
    return scores


def assert_within_ceiling(roots: tuple[Path, ...], repo_root: Path, ceiling: int) -> None:
    offenders = [
        f"{path}:{lineno}:{name} (cc={score})"
        for root in roots
        for path, lineno, name, score in iter_function_scores(root, repo_root)
        if score > ceiling
    ]
    assert not offenders, f"Functions above cyclomatic complexity {ceiling}:\n" + "\n".join(offenders)


def test_production_functions_stay_within_ceiling() -> None:
    assert_within_ceiling(PRODUCTION_ROOTS, REPO_ROOT, MAX_FUNCTION_COMPLEXITY)


def _score_snippet(tmp_path: Path, source: str) -> dict[str, int]:
    sample = tmp_path / "sample.py"
    sample.write_text(source, encoding="utf-8")
    return {name: score for _, _, name, score in iter_function_scores(tmp_path, tmp_path)}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    pass\n", 1),
        ("def f(a):\n    if a:\n        return 1\n", 2),
        ("def f(a):\n    if a:\n        return 1\n    elif a > 1:\n        return 2\n    else:\n        return 3\n", 3),
        ("def f(a):\n    return 1 if a else 2\n", 2),
        ("def f(xs):\n    for x in xs:\n        pass\n", 2),
        ("def f(xs):\n    for x in xs:\n        pass\n    else:\n        pass\n", 3),
        ("def f(a):\n    while a:\n        a -= 1\n    else:\n        pass\n", 3),
        ("async def f(xs):\n    async for x in xs:\n        pass\n", 2),
        (
            "def f():\n    try:\n        pass\n    except OSError:\n        pass\n    except KeyError:\n        pass\n",
            3,
        ),
        ("def f():\n    try:\n        pass\n    except ValueError:\n        pass\n    else:\n        pass\n", 3),
        ("def f(a, b, c):\n    return a and b and c\n", 3),
        ("def f(a, b):\n    return a or b\n", 2),
        ("def f(xs, ys):\n    return [x for x in xs for y in ys if x]\n", 4),
        ("def f(xs):\n    return sum(x for x in xs)\n", 2),
        ("def f(a):\n    assert a\n", 2),
        (
            "def f(v):\n    match v:\n        case 1:\n            pass\n        case 2:\n            pass\n"
            "        case _:\n            pass\n",
            3,
        ),
        ("def f(v):\n    match v:\n        case 1:\n            pass\n        case [x]:\n            pass\n", 3),
        ("def f():\n    return lambda a: 1 if a else 2\n", 2),
    ],
)
def test_counter_scores_each_construct_like_radon(tmp_path: Path, source: str, expected: int) -> None:
    assert _score_snippet(tmp_path, source) == {"f": expected}


def test_nested_functions_and_methods_are_scored_on_their_own(tmp_path: Path) -> None:
    source = (
        "def outer(a):\n"
        "    def inner(b):\n"
        "        if b:\n"
        "            return 1\n"
        "        if a:\n"
        "            return 2\n"
        "    return inner\n"
        "\n"
        "class Sample:\n"
        "    def method(self, a):\n"
        "        if a:\n"
        "            return 1\n"
    )
    assert _score_snippet(tmp_path, source) == {"outer": 1, "outer.<locals>.inner": 3, "Sample.method": 2}


def _branchy_function(name: str, branches: int) -> str:
    body = "".join(f"    if a == {i}:\n        return {i}\n" for i in range(branches))
    return f"def {name}(a):\n{body}    return -1\n"


def test_ceiling_passes_at_limit_and_fails_one_above(tmp_path: Path) -> None:
    ceiling = 5
    sample = tmp_path / "sample.py"
    sample.write_text(_branchy_function("at_limit", ceiling - 1), encoding="utf-8")
    assert_within_ceiling((tmp_path,), tmp_path, ceiling)
    with pytest.raises(AssertionError, match=r"sample\.py:\d+:\w+"):
        assert_within_ceiling((tmp_path,), tmp_path, ceiling - 1)

    sample.write_text(
        _branchy_function("at_limit", ceiling - 1) + "\n" + _branchy_function("above_limit", ceiling),
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match=r"sample\.py:\d+:above_limit \(cc=6\)"):
        assert_within_ceiling((tmp_path,), tmp_path, ceiling)
