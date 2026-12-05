from __future__ import annotations

import ast
from pathlib import Path

import pytest

from holon_coherence.providers.registry import registered_provider_names

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "src" / "holon_coherence"
LOCAL_ENGINE_NAMES = frozenset({"ollama", "vllm"})
EQUALITY_OPS = (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)
MEMBERSHIP_OPS = (ast.In, ast.NotIn)


def _provider_names() -> frozenset[str]:
    return frozenset(registered_provider_names()) | LOCAL_ENGINE_NAMES


def _is_provider_name(node: ast.expr | None, names: frozenset[str]) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names


def _literal_contains_provider_name(node: ast.expr, names: frozenset[str]) -> bool:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_is_provider_name(element, names) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(_is_provider_name(key, names) for key in node.keys)
    return False


def _flags_comparison_pair(left: ast.expr, op: ast.cmpop, right: ast.expr, names: frozenset[str]) -> bool:
    if isinstance(op, EQUALITY_OPS):
        return _is_provider_name(left, names) or _is_provider_name(right, names)
    if isinstance(op, MEMBERSHIP_OPS):
        return _literal_contains_provider_name(right, names)
    return False


def _compare_is_flagged(node: ast.Compare, names: frozenset[str]) -> bool:
    lefts = [node.left, *node.comparators[:-1]]
    return any(
        _flags_comparison_pair(left, op, right, names)
        for left, op, right in zip(lefts, node.ops, node.comparators, strict=True)
    )


def _branch_is_flagged(node: ast.Compare | ast.MatchValue, names: frozenset[str]) -> bool:
    if isinstance(node, ast.Compare):
        return _compare_is_flagged(node, names)
    return _is_provider_name(node.value, names)


def _flagged_lines(source: str, names: frozenset[str]) -> list[int]:
    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Compare, ast.MatchValue)) and _branch_is_flagged(node, names)
    )


def _package_sources() -> list[Path]:
    return [path for path in sorted(PACKAGE_ROOT.rglob("*.py")) if "__pycache__" not in path.parts]


def test_package_has_python_sources() -> None:
    assert _package_sources()


def test_provider_names_include_defaults_and_local_engines() -> None:
    assert {"anthropic", "gemini", "openai", "ollama", "vllm"} <= _provider_names()


def test_core_code_never_branches_on_provider_names() -> None:
    names = _provider_names()
    findings = [
        f"{path.relative_to(REPO_ROOT).as_posix()}:{line}"
        for path in _package_sources()
        for line in _flagged_lines(path.read_text(encoding="utf-8"), names)
    ]
    assert findings == []


@pytest.mark.parametrize(
    "source",
    [
        'provider == "gemini"',
        'provider != "anthropic"',
        'provider in ("openai", "gemini")',
        'match provider:\n    case "anthropic":\n        pass\n',
        '"gemini" == provider',
        'provider is "openai"',
        'provider not in ["anthropic"]',
        'provider in {"vllm"}',
        'provider in {"ollama": 1}',
        'a == b == "openai"',
        'match provider:\n    case "x" | "ollama":\n        pass\n',
    ],
    ids=[
        "eq",
        "not-eq",
        "in-tuple",
        "match-case",
        "reversed-eq",
        "is",
        "not-in-list",
        "in-set",
        "in-dict-keys",
        "chained-eq",
        "match-or-pattern",
    ],
)
def test_detector_flags_provider_name_branch(source: str) -> None:
    assert _flagged_lines(source, _provider_names()) != []


@pytest.mark.parametrize(
    "source",
    [
        '"anthropic" in url_lower',
        'get_provider("anthropic")',
        'provider == "unknown"',
        'register_provider("anthropic", provider)',
        'names = ("anthropic", "openai")',
        'provider in {**other, "x": 1}',
    ],
    ids=["substring", "registry-lookup", "unknown-name", "registration", "data-literal", "dict-spread"],
)
def test_detector_ignores_non_branch_uses(source: str) -> None:
    assert _flagged_lines(source, _provider_names()) == []
