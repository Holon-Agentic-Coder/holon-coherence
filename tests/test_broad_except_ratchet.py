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

SILENT_PASS_ALLOWANCE: dict[str, int] = {}

BROAD_EXCEPT_ALLOWANCE: dict[str, int] = {
    "holon_coherence.commands.ab_test:handle_ab_test": 1,
    "holon_coherence.proxy.addon:MitmproxyAddon._dump_flow_transaction": 1,
    "holon_coherence.proxy.steps.base:run_guarded": 1,
    "holon_coherence.proxy.steps.load_exchange:_translate_bridged": 1,
    "holon_coherence.proxy.steps.sse_tap:_translate_bridged_text": 1,
    "holon_coherence.proxy.wire_log_store:persist_transaction": 1,
}
BROAD_EXCEPT_TOTAL_CAP = 6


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


class _HandlerScanner(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.handlers: list[tuple[str, ast.ExceptHandler]] = []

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

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.handlers.append((".".join(self.scope) or "<module>", node))
        self.generic_visit(node)


def _module_name(rel_path: str) -> str:
    parts = list(Path(rel_path).with_suffix("").parts)
    if parts[0] == "src":
        parts = parts[1:]
    if len(parts) > 1 and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _broad_handlers(module: str, source: str) -> list[tuple[str, ast.ExceptHandler]]:
    scanner = _HandlerScanner()
    scanner.visit(ast.parse(source))
    return [(f"{module}:{qualname}", node) for qualname, node in scanner.handlers if _is_broad_except_handler(node)]


def _scan_broad_except_symbols(module: str, source: str) -> list[tuple[str, int]]:
    return [(symbol, node.lineno) for symbol, node in _broad_handlers(module, source)]


def _scan_silent_passes(source: str) -> list[int]:
    return sorted(node.lineno for node in _except_handlers(source) if _is_silent_pass_handler(node))


def _iter_scanned_sources(roots: tuple[Path, ...] = SCAN_ROOTS) -> Iterator[tuple[str, str]]:
    for py_file in sorted(path for root in roots for path in root.rglob("*.py")):
        yield py_file.relative_to(REPO_ROOT).as_posix(), py_file.read_text(encoding="utf-8")


def _repo_broad_except_symbols(roots: tuple[Path, ...] = SCAN_ROOTS) -> list[tuple[str, int]]:
    return [
        entry
        for rel_path, source in _iter_scanned_sources(roots)
        for entry in _scan_broad_except_symbols(_module_name(rel_path), source)
    ]


def _count_symbols(entries: list[tuple[str, int]]) -> dict[str, list[int]]:
    symbol_lines: dict[str, list[int]] = {}
    for symbol, line in entries:
        symbol_lines.setdefault(symbol, []).append(line)
    return symbol_lines


def _find_allowance_violations(symbol_lines: dict[str, list[int]], allowance: dict[str, int]) -> list[str]:
    violations: list[str] = []
    for symbol, lines in sorted(symbol_lines.items()):
        allowed = allowance.get(symbol, 0)
        if len(lines) > allowed:
            violations.append(
                f"{symbol}: found {len(lines)} broad except handler(s) at lines {lines}, allowance is {allowed}"
            )
    return violations


def _find_inexact_allowances(symbol_lines: dict[str, list[int]], allowance: dict[str, int]) -> list[str]:
    violations: list[str] = []
    for symbol, allowed in sorted(allowance.items()):
        found = len(symbol_lines.get(symbol, []))
        if found == 0:
            violations.append(f"{symbol}: allowance {allowed} names a symbol with no broad except handler")
        elif found < allowed:
            violations.append(f"{symbol}: allowance is {allowed} but found {found} broad except handler(s)")
    return violations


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


def test_broad_excepts_belong_to_allowed_symbols() -> None:
    symbol_lines = _count_symbols(_repo_broad_except_symbols())
    assert _find_allowance_violations(symbol_lines, BROAD_EXCEPT_ALLOWANCE) == []


def test_broad_except_allowance_is_exact() -> None:
    symbol_lines = _count_symbols(_repo_broad_except_symbols())
    assert _find_inexact_allowances(symbol_lines, BROAD_EXCEPT_ALLOWANCE) == []


def test_broad_except_total_cap_matches_allowance() -> None:
    assert sum(BROAD_EXCEPT_ALLOWANCE.values()) == BROAD_EXCEPT_TOTAL_CAP == 6
    assert len(_repo_broad_except_symbols()) == BROAD_EXCEPT_TOTAL_CAP


def test_allowed_broad_excepts_under_src_carry_why_reason_and_call() -> None:
    missing_why: list[str] = []
    silent: list[str] = []
    for rel_path, source in _iter_scanned_sources((SRC_ROOT,)):
        if lines := _find_missing_why_lines(source):
            missing_why.append(f"{rel_path}: broad except without '{WHY_COMMENT_PREFIX}' reason at lines {lines}")
        silent.extend(
            f"{symbol}:{handler.lineno}"
            for symbol, handler in _broad_handlers(_module_name(rel_path), source)
            if not any(isinstance(node, ast.Call) for stmt in handler.body for node in ast.walk(stmt))
        )
    assert missing_why == []
    assert silent == []


def test_module_name_strips_src_and_package_init() -> None:
    assert _module_name("src/holon_coherence/proxy/addon.py") == "holon_coherence.proxy.addon"
    assert _module_name("src/holon_coherence/proxy/__init__.py") == "holon_coherence.proxy"
    assert _module_name("scripts/pre_commit_check.py") == "scripts.pre_commit_check"


def test_scanner_keys_handlers_by_enclosing_qualified_name() -> None:
    source = (
        "try:\n    x = 1\nexcept Exception:\n    x = 2\n"
        "def f():\n    try:\n        return 1\n    except Exception:\n        return 2\n"
        "class C:\n"
        "    try:\n        y = 1\n    except Exception:\n        y = 2\n"
        "    def meth(self):\n        try:\n            return 1\n        except Exception:\n            return 2\n"
        "def outer():\n    def inner():\n        try:\n            return 1\n        except:\n            return 2\n"
        "    return inner\n"
        "async def coro():\n    try:\n        return 1\n    except (ValueError, Exception):\n        return 2\n"
        "def narrow():\n    try:\n        return 1\n    except ValueError:\n        return 2\n"
    )
    assert [symbol for symbol, _line in _scan_broad_except_symbols("m", source)] == [
        "m:<module>",
        "m:f",
        "m:C",
        "m:C.meth",
        "m:outer.inner",
        "m:coro",
    ]


def test_scanner_finds_handlers_nested_in_handlers() -> None:
    source = (
        "def f():\n    try:\n        return 1\n    except Exception:\n"
        "        try:\n            return 2\n        except BaseException:\n            return 3\n"
    )
    assert _scan_broad_except_symbols("m", source) == [("m:f", 4), ("m:f", 7)]


def test_symbol_keys_survive_line_moves() -> None:
    source = "def f():\n    try:\n        return 1\n    except Exception:\n        return 2\n"
    moved = "\n\n\ndef unrelated():\n    return None\n" + source
    original = _scan_broad_except_symbols("m", source)
    shifted = _scan_broad_except_symbols("m", moved)
    assert [symbol for symbol, _ in original] == [symbol for symbol, _ in shifted] == ["m:f"]
    assert [line for _, line in original] != [line for _, line in shifted]
    assert _find_allowance_violations(_count_symbols(shifted), {"m:f": 1}) == []
    assert _find_inexact_allowances(_count_symbols(shifted), {"m:f": 1}) == []


def test_allowance_rejects_unlisted_and_excess_handlers() -> None:
    symbol_lines = _count_symbols([("m:new", 3), ("m:capped", 10), ("m:capped", 20), ("m:equal", 5)])
    assert _find_allowance_violations(symbol_lines, {"m:capped": 1, "m:equal": 1}) == [
        "m:capped: found 2 broad except handler(s) at lines [10, 20], allowance is 1",
        "m:new: found 1 broad except handler(s) at lines [3], allowance is 0",
    ]


def test_inexact_allowances_reported() -> None:
    symbol_lines = _count_symbols([("m:shrunk", 4), ("m:exact", 8)])
    assert _find_inexact_allowances(symbol_lines, {"m:shrunk": 2, "m:exact": 1, "m:gone": 1}) == [
        "m:gone: allowance 1 names a symbol with no broad except handler",
        "m:shrunk: allowance is 2 but found 1 broad except handler(s)",
    ]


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


def test_missing_why_reason_detected() -> None:
    bare_src = "try:\n    x = 1\nexcept Exception:\n    x = 2\n"
    why_src = "try:\n    x = 1\nexcept Exception:  # why: x\n    x = 2\n"
    string_src = 'try:\n    x = 1\nexcept Exception: x = "# why: x"\n'
    neighbour_src = "try:\n    x = 1  # why: x\nexcept Exception:\n    x = 2\n"

    assert _find_missing_why_lines(bare_src) == [3]
    assert _find_missing_why_lines(why_src) == []
    assert _find_missing_why_lines(string_src) == [3]
    assert _find_missing_why_lines(neighbour_src) == [3]
