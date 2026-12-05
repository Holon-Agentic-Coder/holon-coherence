from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
SCAN_ROOTS = (SRC_ROOT, REPO_ROOT / "scripts")
WHY_COMMENT_PREFIX = "# why: "
WHY_REASON_EXEMPT_MODULES = frozenset({"src/holon_coherence/metrics/aggregation.py"})

SILENT_PASS_ALLOWANCE: dict[str, int] = {}

BROAD_EXCEPT_CAPS: dict[str, int] = {
    "scripts/pre_commit_check.py": 2,
    "src/holon_coherence/commands/ab_test.py": 1,
    "src/holon_coherence/metrics/aggregation.py": 1,
    "src/holon_coherence/proxy/addon.py": 3,
    "src/holon_coherence/proxy/steps/base.py": 1,
    "src/holon_coherence/proxy/steps/identify_provider.py": 1,
    "src/holon_coherence/proxy/steps/load_exchange.py": 1,
    "src/holon_coherence/proxy/steps/sse_tap.py": 1,
    "src/holon_coherence/proxy/wire_log.py": 1,
    "src/holon_coherence/proxy/wire_log_store.py": 2,
}
BROAD_EXCEPT_TOTAL_CAP = 14


def _is_broad_except_handler(node: ast.ExceptHandler) -> bool:
    if node.type is None:
        return True
    if isinstance(node.type, ast.Name):
        return node.type.id in {"Exception", "BaseException"}
    if isinstance(node.type, ast.Tuple):
        return any(isinstance(elt, ast.Name) and elt.id in {"Exception", "BaseException"} for elt in node.type.elts)
    return False


def _is_silent_pass_handler(node: ast.ExceptHandler) -> bool:
    if len(node.body) != 1:
        return False
    stmt = node.body[0]
    if isinstance(stmt, ast.Pass):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _except_handlers(source: str) -> Iterator[ast.ExceptHandler]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler):
            yield node


def _scan_broad_excepts(source: str) -> list[int]:
    return sorted(node.lineno for node in _except_handlers(source) if _is_broad_except_handler(node))


def _scan_silent_passes(source: str) -> list[int]:
    return sorted(node.lineno for node in _except_handlers(source) if _is_silent_pass_handler(node))


def _iter_scanned_sources(roots: tuple[Path, ...] = SCAN_ROOTS) -> Iterator[tuple[str, str]]:
    for py_file in sorted(path for root in roots for path in root.rglob("*.py")):
        yield py_file.relative_to(REPO_ROOT).as_posix(), py_file.read_text(encoding="utf-8")


def _find_ratchet_violations(module_counts: dict[str, list[int]], caps: dict[str, int]) -> list[str]:
    violations: list[str] = []
    for rel_path, lines in sorted(module_counts.items()):
        cap = caps.get(rel_path, 0)
        if len(lines) > cap:
            violations.append(f"{rel_path}: found {len(lines)} broad except handler(s) at lines {lines}, cap is {cap}")
    return violations


def _find_total_cap_violation(module_counts: dict[str, list[int]], total_cap: int) -> list[str]:
    total = sum(len(lines) for lines in module_counts.values())
    if total > total_cap:
        return [f"found {total} broad except handler(s) in total, cap is {total_cap}"]
    return []


def _find_silent_pass_violations(module_counts: dict[str, list[int]], allowance: dict[str, int]) -> list[str]:
    violations: list[str] = []
    for rel_path, lines in sorted(module_counts.items()):
        allowed = allowance.get(rel_path, 0)
        if len(lines) > allowed:
            violations.append(f"{rel_path}: silent except pass at lines {lines}, allowance is {allowed}")
    return violations


def _find_inexact_silent_pass_allowances(allowance: dict[str, int], repo_root: Path = REPO_ROOT) -> list[str]:
    violations: list[str] = []
    for rel_path, allowed in sorted(allowance.items()):
        path = repo_root / rel_path
        if not path.is_file():
            violations.append(f"{rel_path}: allowance {allowed} names a missing file")
            continue
        found = len(_scan_silent_passes(path.read_text(encoding="utf-8")))
        if found != allowed:
            violations.append(f"{rel_path}: allowance is {allowed} but found {found} silent except pass(es)")
    return violations


def _find_missing_why_lines(source: str) -> list[int]:
    comment_rows: dict[int, list[str]] = {}
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            comment_rows.setdefault(token.start[0], []).append(token.string)
    return [
        line
        for line in _scan_broad_excepts(source)
        if not any(comment.startswith(WHY_COMMENT_PREFIX) for comment in comment_rows.get(line, []))
    ]


def test_no_silent_except_pass_outside_allowance() -> None:
    module_counts = {rel_path: _scan_silent_passes(source) for rel_path, source in _iter_scanned_sources()}
    assert _find_silent_pass_violations(module_counts, SILENT_PASS_ALLOWANCE) == []


def test_silent_pass_allowance_is_exact() -> None:
    assert _find_inexact_silent_pass_allowances(SILENT_PASS_ALLOWANCE) == []


def test_inexact_silent_pass_allowances_reported(tmp_path: Path) -> None:
    silent_src = "try:\n    x = 1\nexcept OSError:\n    pass\n"
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "stale_mod.py").write_text(silent_src, encoding="utf-8")
    (tmp_path / "src" / "exact_mod.py").write_text(silent_src, encoding="utf-8")
    (tmp_path / "src" / "clean_mod.py").write_text("x = 1\n", encoding="utf-8")

    violations = _find_inexact_silent_pass_allowances(
        {"src/stale_mod.py": 2, "src/exact_mod.py": 1, "src/gone_mod.py": 1, "src/clean_mod.py": 1},
        repo_root=tmp_path,
    )
    assert violations == [
        "src/clean_mod.py: allowance is 1 but found 0 silent except pass(es)",
        "src/gone_mod.py: allowance 1 names a missing file",
        "src/stale_mod.py: allowance is 2 but found 1 silent except pass(es)",
    ]


def test_broad_except_caps_list_existing_modules_and_sum_to_total() -> None:
    missing = [rel_path for rel_path in sorted(BROAD_EXCEPT_CAPS) if not (REPO_ROOT / rel_path).is_file()]
    assert missing == []
    assert sum(BROAD_EXCEPT_CAPS.values()) == BROAD_EXCEPT_TOTAL_CAP


def test_broad_except_counts_within_module_caps() -> None:
    module_counts = {rel_path: _scan_broad_excepts(source) for rel_path, source in _iter_scanned_sources()}
    assert _find_ratchet_violations(module_counts, BROAD_EXCEPT_CAPS) == []


def test_broad_except_total_within_cap() -> None:
    module_counts = {rel_path: _scan_broad_excepts(source) for rel_path, source in _iter_scanned_sources()}
    assert _find_total_cap_violation(module_counts, BROAD_EXCEPT_TOTAL_CAP) == []


def test_broad_excepts_under_src_carry_why_reason() -> None:
    violations = [
        f"{rel_path}: broad except without '{WHY_COMMENT_PREFIX}' reason at lines {lines}"
        for rel_path, source in _iter_scanned_sources((SRC_ROOT,))
        if rel_path not in WHY_REASON_EXEMPT_MODULES and (lines := _find_missing_why_lines(source))
    ]
    assert violations == []


def test_why_reason_exemptions_are_exact() -> None:
    for rel_path in sorted(WHY_REASON_EXEMPT_MODULES):
        source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert _find_missing_why_lines(source) == _scan_broad_excepts(source) != []


def test_ratchet_rejects_unratcheted_broad_except_and_bare_except() -> None:
    broad_src = "try:\n    x = 1\nexcept Exception as exc:\n    print(exc)\n"
    bare_src = "try:\n    x = 1\nexcept:\n    print('err')\n"

    broad_lines = _scan_broad_excepts(broad_src)
    bare_lines = _scan_broad_excepts(bare_src)
    assert broad_lines == [3]
    assert bare_lines == [3]

    violations = _find_ratchet_violations(
        {
            "src/holon_coherence/new_mod.py": broad_lines,
            "src/holon_coherence/bare_mod.py": bare_lines,
            "src/holon_coherence/capped_mod.py": [10, 20],
        },
        {"src/holon_coherence/capped_mod.py": 1},
    )
    assert len(violations) == 3
    assert any("new_mod.py" in v for v in violations)
    assert any("bare_mod.py" in v for v in violations)
    assert any("capped_mod.py" in v for v in violations)


def test_ratchet_allows_equal_or_lower_broad_except_counts() -> None:
    violations = _find_ratchet_violations(
        {
            "src/holon_coherence/equal_mod.py": [10, 20],
            "src/holon_coherence/lower_mod.py": [15],
            "src/holon_coherence/zero_mod.py": [],
        },
        {
            "src/holon_coherence/equal_mod.py": 2,
            "src/holon_coherence/lower_mod.py": 3,
            "src/holon_coherence/zero_mod.py": 1,
        },
    )
    assert violations == []


def test_ratchet_detects_silent_pass_of_any_type() -> None:
    silent_src = "try:\n    x = 1\nexcept Exception:\n    pass\n"
    ellipsis_src = "try:\n    x = 1\nexcept:\n    ...\n"
    narrowed_src = "try:\n    x = 1\nexcept (OSError, ValueError):\n    pass\n"
    import_src = "try:\n    import x\nexcept ImportError:\n    pass\n"

    assert (_scan_broad_excepts(silent_src), _scan_silent_passes(silent_src)) == ([3], [3])
    assert (_scan_broad_excepts(ellipsis_src), _scan_silent_passes(ellipsis_src)) == ([3], [3])
    assert (_scan_broad_excepts(narrowed_src), _scan_silent_passes(narrowed_src)) == ([], [3])
    assert (_scan_broad_excepts(import_src), _scan_silent_passes(import_src)) == ([], [3])

    violations = _find_silent_pass_violations(
        {"src/holon_coherence/new_mod.py": [3], "src/holon_coherence/allowed_mod.py": [7]},
        {"src/holon_coherence/allowed_mod.py": 1},
    )
    assert violations == ["src/holon_coherence/new_mod.py: silent except pass at lines [3], allowance is 0"]


def test_total_cap_flags_excess() -> None:
    module_counts = {"src/holon_coherence/a_mod.py": [1, 2], "src/holon_coherence/b_mod.py": [3, 4]}
    caps = {"src/holon_coherence/a_mod.py": 2, "src/holon_coherence/b_mod.py": 2}

    assert _find_ratchet_violations(module_counts, caps) == []
    assert len(_find_total_cap_violation(module_counts, 3)) == 1
    assert _find_total_cap_violation(module_counts, 4) == []


def test_missing_why_reason_detected() -> None:
    bare_src = "try:\n    x = 1\nexcept Exception:\n    x = 2\n"
    why_src = "try:\n    x = 1\nexcept Exception:  # why: x\n    x = 2\n"
    string_src = 'try:\n    x = 1\nexcept Exception: x = "# why: x"\n'
    neighbour_src = "try:\n    x = 1  # why: x\nexcept Exception:\n    x = 2\n"

    assert _find_missing_why_lines(bare_src) == [3]
    assert _find_missing_why_lines(why_src) == []
    assert _find_missing_why_lines(string_src) == [3]
    assert _find_missing_why_lines(neighbour_src) == [3]
