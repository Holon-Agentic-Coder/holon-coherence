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


MAX_BRANCH_COMPLEXITY = 15
MAX_NESTING_DEPTH = 4
NESTING_ALLOWANCE = {"holon_coherence.proxy.wire_log.is_flow_passive": 5}

BRANCH_INCREMENTS: dict[type[ast.AST], Callable[[Any], int]] = {
    ast.If: lambda node: 1,
    ast.For: lambda node: 1,
    ast.AsyncFor: lambda node: 1,
    ast.While: lambda node: 1,
    ast.With: lambda node: 1,
    ast.AsyncWith: lambda node: 1,
    ast.IfExp: lambda node: 1,
    ast.ExceptHandler: lambda node: 1,
    ast.match_case: lambda node: 1,
    ast.comprehension: lambda node: 1 + len(node.ifs),
    ast.BoolOp: lambda node: len(node.values) - 1,
}

NESTING_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.TryStar)


def branch_complexity(func: FunctionNode) -> int:
    score = 1
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, SCOPE_NODES):
            continue
        increment = BRANCH_INCREMENTS.get(type(node))
        score += increment(node) if increment else 0
        stack.extend(ast.iter_child_nodes(node))
    return score


def _deepest(node: ast.AST, depth: int) -> int:
    deepest = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, SCOPE_NODES):
            continue
        child_depth = depth + isinstance(child, NESTING_NODES)
        deepest = max(deepest, _deepest(child, child_depth))
    return deepest


def nesting_depth(func: FunctionNode) -> int:
    return max((_deepest(stmt, int(isinstance(stmt, NESTING_NODES))) for stmt in func.body), default=0)


def _module_name(py_file: Path, root: Path) -> str:
    return ".".join(py_file.relative_to(root.parent).with_suffix("").parts)


def iter_shape_scores(root: Path) -> list[tuple[str, str, int, int]]:
    scores: list[tuple[str, str, int, int]] = []
    for py_file in sorted(root.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        module = _module_name(py_file, root)
        for qualname, func in _iter_functions(tree, ""):
            location = f"{py_file.relative_to(root.parent).as_posix()}:{func.lineno}"
            scores.append((f"{module}.{qualname}", location, branch_complexity(func), nesting_depth(func)))
    return scores


def _depth_violation(key: str, location: str, depth: int, max_depth: int, allowance: dict[str, int]) -> list[str]:
    if depth <= max_depth or allowance.get(key, max_depth) >= depth:
        return []
    return [f"{location}:{key} (nesting={depth})"]


def _stale_allowances(depths: dict[str, int], max_depth: int, allowance: dict[str, int]) -> list[str]:
    return [f"stale allowance {key}" for key in allowance if key not in depths or depths[key] <= max_depth]


def shape_violations(roots: tuple[Path, ...], max_cc: int, max_depth: int, allowance: dict[str, int]) -> list[str]:
    violations: list[str] = []
    depths: dict[str, int] = {}
    for root in roots:
        for key, location, complexity, depth in iter_shape_scores(root):
            depths[key] = depth
            if complexity > max_cc:
                violations.append(f"{location}:{key} (complexity={complexity})")
            violations.extend(_depth_violation(key, location, depth, max_depth, allowance))
    return violations + _stale_allowances(depths, max_depth, allowance)


def test_production_functions_stay_within_branch_and_nesting_ceilings() -> None:
    violations = shape_violations(PRODUCTION_ROOTS, MAX_BRANCH_COMPLEXITY, MAX_NESTING_DEPTH, NESTING_ALLOWANCE)
    assert violations == [], "Functions above complexity or nesting ceilings:\n" + "\n".join(violations)


def _shape_snippet(tmp_path: Path, source: str) -> dict[str, tuple[int, int]]:
    package = tmp_path / "pkg"
    package.mkdir(exist_ok=True)
    (package / "sample.py").write_text(source, encoding="utf-8")
    return {key: (complexity, depth) for key, _, complexity, depth in iter_shape_scores(package)}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    pass\n", 1),
        ("def f(a):\n    if a:\n        return 1\n    elif a > 1:\n        return 2\n", 3),
        ("def f(xs):\n    for x in xs:\n        pass\n    else:\n        pass\n", 2),
        ("def f(a):\n    while a:\n        a -= 1\n    else:\n        pass\n", 2),
        ("def f(p):\n    with open(p) as fh:\n        return fh\n", 2),
        ("async def f(p):\n    async with p as fh:\n        return fh\n", 2),
        ("async def f(xs):\n    async for x in xs:\n        pass\n", 2),
        ("def f(a):\n    return 1 if a else 2\n", 2),
        (
            "def f():\n    try:\n        pass\n    except OSError:\n        pass\n    except KeyError:\n        pass\n"
            "    else:\n        pass\n",
            3,
        ),
        (
            "def f(v):\n    match v:\n        case 1:\n            pass\n        case 2:\n            pass\n"
            "        case _:\n            pass\n",
            4,
        ),
        ("def f(xs, ys):\n    return [x for x in xs for y in ys if x if y]\n", 5),
        ("def f(a, b, c):\n    return a and b and c\n", 3),
        ("def f(a):\n    assert a\n", 1),
    ],
)
def test_branch_complexity_scores_each_construct(tmp_path: Path, source: str, expected: int) -> None:
    assert _shape_snippet(tmp_path, source)["pkg.sample.f"][0] == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    return 1\n", 0),
        ("def f(a):\n    if a:\n        return 1\n", 1),
        (
            "def f(a):\n    if a:\n        return 1\n    elif a > 1:\n        return 2\n"
            "    elif a > 2:\n        return 3\n",
            3,
        ),
        (
            "def f(p):\n    try:\n        with open(p) as fh:\n            return fh\n"
            "    except OSError:\n        pass\n",
            2,
        ),
        ("def f(xs):\n    for x in xs:\n        for y in x:\n            while y:\n                y -= 1\n", 3),
        ("def f(xs):\n    return [x for x in xs if x]\n", 0),
    ],
)
def test_nesting_depth_counts_block_levels(tmp_path: Path, source: str, expected: int) -> None:
    assert _shape_snippet(tmp_path, source)["pkg.sample.f"][1] == expected


def _nested_function(name: str, depth: int) -> str:
    lines = [f"def {name}(a):"]
    lines.extend(f"{'    ' * (level + 1)}if a > {level}:" for level in range(depth))
    lines.append(f"{'    ' * (depth + 1)}return a")
    return "\n".join(lines) + "\n"


def test_ceilings_pass_at_limit_and_fail_one_above(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text(
        _branchy_function("cc_at_limit", 14) + _nested_function("depth_at_limit", 4), encoding="utf-8"
    )
    assert shape_violations((tmp_path,), 15, 4, {}) == []
    (tmp_path / "sample.py").write_text(
        _branchy_function("cc_above", 15) + _nested_function("depth_above", 5), encoding="utf-8"
    )
    violations = shape_violations((tmp_path,), 15, 4, {})
    assert len(violations) == 2
    assert violations[0].endswith(f"{tmp_path.name}.sample.cc_above (complexity=16)")
    assert violations[1].endswith(f"{tmp_path.name}.sample.depth_above (nesting=5)")


def test_nested_functions_and_methods_are_shaped_on_their_own(tmp_path: Path) -> None:
    source = (
        "def outer(a):\n"
        "    if a:\n"
        "        def inner(b):\n"
        "            with b:\n"
        "                if b:\n"
        "                    return 1\n"
        "        return inner\n"
        "\n"
        "class Sample:\n"
        "    def method(self, a):\n"
        "        if a:\n"
        "            return 1\n"
    )
    assert _shape_snippet(tmp_path, source) == {
        "pkg.sample.outer": (2, 1),
        "pkg.sample.outer.<locals>.inner": (3, 2),
        "pkg.sample.Sample.method": (2, 1),
    }


def _allowance_violations(tmp_path: Path, depth: int, allowance: dict[str, int]) -> list[str]:
    package = tmp_path / "pkg"
    package.mkdir(exist_ok=True)
    (package / "sample.py").write_text(_nested_function("deep", depth), encoding="utf-8")
    return shape_violations((package,), 15, 4, allowance)


def test_allowance_holds_entry_at_its_depth(tmp_path: Path) -> None:
    assert _allowance_violations(tmp_path, 5, {"pkg.sample.deep": 5}) == []


def test_allowance_fails_when_depth_grows(tmp_path: Path) -> None:
    violations = _allowance_violations(tmp_path, 6, {"pkg.sample.deep": 5})
    assert len(violations) == 1
    assert violations[0].endswith("pkg.sample.deep (nesting=6)")


def test_allowance_for_missing_function_is_stale(tmp_path: Path) -> None:
    assert _allowance_violations(tmp_path, 2, {"pkg.sample.gone": 5}) == ["stale allowance pkg.sample.gone"]


def test_allowance_for_flattened_function_is_stale(tmp_path: Path) -> None:
    assert _allowance_violations(tmp_path, 4, {"pkg.sample.deep": 5}) == ["stale allowance pkg.sample.deep"]


def test_module_name_is_dotted_relative_to_root_parent(tmp_path: Path) -> None:
    root = tmp_path / "src" / "holon_coherence"
    assert _module_name(root / "proxy" / "wire_log.py", root) == "holon_coherence.proxy.wire_log"
    assert _module_name(tmp_path / "scripts" / "x.py", tmp_path / "scripts") == "scripts.x"
