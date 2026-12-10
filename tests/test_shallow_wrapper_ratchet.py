from __future__ import annotations

import ast
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
SCAN_ROOTS = (SRC_ROOT, REPO_ROOT / "scripts")
MAX_WRAPPER_LINES = 4

CLI_ENTRY = "cli-entry"
PROTOCOL_METHOD = "protocol-method"
FRAMEWORK_HOOK = "framework-hook"
TEST_SEAM = "test-seam"
DOMAIN_OPERATION = "domain-operation"
HELD_OUT_FIXED = "held-out-fixed"
AGENT_QUERY_TOOL = "agent-query-tool"
SEAM_REASONS: frozenset[str] = frozenset(
    {CLI_ENTRY, PROTOCOL_METHOD, FRAMEWORK_HOOK, TEST_SEAM, DOMAIN_OPERATION, HELD_OUT_FIXED, AGENT_QUERY_TOOL}
)

SHALLOW_WRAPPER_ALLOWANCE: dict[str, str] = {
    "holon_coherence.benchmark.held_out_defect_handlers:scrub_payload_redacts_openai_api_key": HELD_OUT_FIXED,
    "holon_coherence.benchmark.held_out_defect_handlers:scrub_payload_redacts_x_api_key": HELD_OUT_FIXED,
    "holon_coherence.benchmark.held_out_proxy_handlers:host_address_accepts_private_lan": HELD_OUT_FIXED,
    "holon_coherence.benchmark.held_out_proxy_handlers:scrub_payload_redacts_credentials_in_list": HELD_OUT_FIXED,
    "holon_coherence.benchmark.held_out_proxy_handlers:scrub_payload_redacts_nested_auth": HELD_OUT_FIXED,
    "holon_coherence.benchmark.pass_at_1:utc_now": TEST_SEAM,
    "holon_coherence.commands.ab_test:handle": CLI_ENTRY,
    "holon_coherence.commands.ca:handle": CLI_ENTRY,
    "holon_coherence.commands.docker_ops:stop_proxy_container": TEST_SEAM,
    "holon_coherence.commands.metrics:_read_offline_metrics": TEST_SEAM,
    "holon_coherence.commands.metrics:handle": CLI_ENTRY,
    "holon_coherence.commands.runner:handle": CLI_ENTRY,
    "holon_coherence.commands.stop:handle": CLI_ENTRY,
    "holon_coherence.commands.web_token:handle": CLI_ENTRY,
    "holon_coherence.commands.web_token:save_web_token": TEST_SEAM,
    "holon_coherence.container.lifecycle:is_in_container": TEST_SEAM,
    "holon_coherence.experimental.rag_indexer:RAGCodebaseIndexer.graph_find_symbol": AGENT_QUERY_TOOL,
    "holon_coherence.host_local:encode_targets": DOMAIN_OPERATION,
    "holon_coherence.host_local:normalize_host": TEST_SEAM,
    "holon_coherence.host_local:targets_from_env": DOMAIN_OPERATION,
    "holon_coherence.hybrid_cache:HybridCacheStore._prefix_key_from_normalized": HELD_OUT_FIXED,
    "holon_coherence.hybrid_cache:HybridCacheStore._tokenize": HELD_OUT_FIXED,
    "holon_coherence.hybrid_cache:scrub_sensitive_data": HELD_OUT_FIXED,
    "holon_coherence.metrics_math:SampleAccumulator.average": PROTOCOL_METHOD,
    "holon_coherence.metrics_math:compute_tail_prefill_tps": DOMAIN_OPERATION,
    "holon_coherence.parsers.sse:extract_sse_token_counts": DOMAIN_OPERATION,
    "holon_coherence.providers.anthropic_cache_control:sanitize_and_normalize_cache_controls": DOMAIN_OPERATION,
    "holon_coherence.providers.gemini:GeminiProvider.is_cloud_host": PROTOCOL_METHOD,
    "holon_coherence.proxy.addon:MITMProxyInterceptor.detect_provider": PROTOCOL_METHOD,
    "holon_coherence.proxy.addon:MitmproxyAddon.done": FRAMEWORK_HOOK,
    "holon_coherence.proxy.dashboard:render_dashboard_html": DOMAIN_OPERATION,
    "holon_coherence.proxy.wire_log:_write_transaction_sync": TEST_SEAM,
    "holon_coherence.reduction_passes:ReductionPassRegistry.__iter__": PROTOCOL_METHOD,
    "holon_coherence.reduction_passes:ReductionPassRegistry.__len__": PROTOCOL_METHOD,
    "holon_coherence.reduction_passes:ReductionPassRegistry.get": PROTOCOL_METHOD,
    "holon_coherence.reduction_passes:ReductionPassRegistry.names": PROTOCOL_METHOD,
    "holon_coherence.reduction_passes:ReductionPassRegistry.unregister": PROTOCOL_METHOD,
    "holon_coherence.reduction_passes:default_pass_registry": DOMAIN_OPERATION,
    "holon_coherence:__dir__": FRAMEWORK_HOOK,
    "scripts.ci_timing_record:TimingRecord.to_json": PROTOCOL_METHOD,
    "scripts.ci_timing_record:notice": DOMAIN_OPERATION,
    "scripts.ci_timing_verdict:count_new_tests": DOMAIN_OPERATION,
    "scripts.ci_timing_verdict:rolling_median": DOMAIN_OPERATION,
    "scripts.module_budget_base:_run_git": TEST_SEAM,
}
SHALLOW_WRAPPER_TOTAL_CAP = 44


def _module_name(rel_path: str) -> str:
    parts = list(Path(rel_path).with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if len(parts) > 1 and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_docstring_stmt(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _is_shallow_wrapper(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if node.end_lineno is None or (node.end_lineno - node.lineno + 1) > MAX_WRAPPER_LINES:
        return False
    body = node.body
    if body and _is_docstring_stmt(body[0]):
        body = body[1:]
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Return):
        return isinstance(stmt.value, ast.Call)
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Call)
    return False


class _WrapperScanner(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.wrappers: list[tuple[str, int]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        if _is_shallow_wrapper(node):
            self.wrappers.append((".".join(self.scope), node.lineno))
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)


def _scan_shallow_wrapper_symbols(module: str, source: str) -> list[tuple[str, int]]:
    scanner = _WrapperScanner()
    scanner.visit(ast.parse(source))
    return [(f"{module}:{qualname}", lineno) for qualname, lineno in scanner.wrappers]


def _iter_scanned_sources(roots: tuple[Path, ...] = SCAN_ROOTS) -> Iterator[tuple[str, str]]:
    for py_file in sorted(path for root in roots for path in root.rglob("*.py")):
        yield py_file.relative_to(REPO_ROOT).as_posix(), py_file.read_text(encoding="utf-8")


def _repo_shallow_wrapper_symbols(roots: tuple[Path, ...] = SCAN_ROOTS) -> list[tuple[str, int]]:
    return [
        entry
        for rel_path, source in _iter_scanned_sources(roots)
        for entry in _scan_shallow_wrapper_symbols(_module_name(rel_path), source)
    ]


def _find_unlisted_wrappers(detected: list[tuple[str, int]], allowance: Collection[str]) -> list[str]:
    return sorted(
        f"{symbol} (line {lineno}): shallow wrapper not in SHALLOW_WRAPPER_ALLOWANCE"
        for symbol, lineno in detected
        if symbol not in allowance
    )


def _find_stale_allowances(detected: list[tuple[str, int]], allowance: Collection[str]) -> list[str]:
    detected_symbols = {symbol for symbol, _lineno in detected}
    return sorted(
        f"{symbol}: allowance names a symbol that is no longer a shallow wrapper"
        for symbol in allowance
        if symbol not in detected_symbols
    )


def _find_unjustified_allowances(allowance: Mapping[str, str]) -> list[str]:
    return sorted(
        f"{symbol}: allowance reason {reason!r} is not in SEAM_REASONS"
        for symbol, reason in allowance.items()
        if reason not in SEAM_REASONS
    )


def test_shallow_wrappers_belong_to_allowance() -> None:
    detected = _repo_shallow_wrapper_symbols()
    assert _find_unlisted_wrappers(detected, SHALLOW_WRAPPER_ALLOWANCE) == []


def test_shallow_wrapper_allowance_is_exact() -> None:
    detected = _repo_shallow_wrapper_symbols()
    assert _find_stale_allowances(detected, SHALLOW_WRAPPER_ALLOWANCE) == []


def test_shallow_wrapper_total_cap_matches_allowance() -> None:
    detected = _repo_shallow_wrapper_symbols()
    assert len(SHALLOW_WRAPPER_ALLOWANCE) == SHALLOW_WRAPPER_TOTAL_CAP <= 44
    assert len(detected) == SHALLOW_WRAPPER_TOTAL_CAP
    assert len({symbol for symbol, _lineno in detected}) == len(detected)


def test_every_allowance_entry_names_a_seam_reason() -> None:
    assert _find_unjustified_allowances(SHALLOW_WRAPPER_ALLOWANCE) == []


def test_unlisted_seam_reason_detected() -> None:
    allowance = {"m:ok": TEST_SEAM, "m:bad": "convenience", "m:blank": ""}
    assert _find_unjustified_allowances(allowance) == [
        "m:bad: allowance reason 'convenience' is not in SEAM_REASONS",
        "m:blank: allowance reason '' is not in SEAM_REASONS",
    ]


def test_docstring_then_call_counts_for_return_expr_and_async() -> None:
    source = (
        "def ret_doc(x):\n"
        '    """Forward call."""\n'
        "    return target(x)\n"
        "\n"
        "def expr_doc(x):\n"
        '    """Side-effect call."""\n'
        "    target(x)\n"
        "\n"
        "async def async_doc(x):\n"
        '    """Async forward."""\n'
        "    return target(x)\n"
        "\n"
        "def docstring_only():\n"
        '    """Not a wrapper."""\n'
    )
    assert [symbol for symbol, _lineno in _scan_shallow_wrapper_symbols("m", source)] == [
        "m:ret_doc",
        "m:expr_doc",
        "m:async_doc",
    ]


def test_line_span_boundary_four_vs_five_lines() -> None:
    source = (
        "def four_lines(\n"
        "    a,\n"
        "):\n"
        "    return target(a)\n"
        "\n"
        "def five_lines(\n"
        "    a,\n"
        "    b,\n"
        "):\n"
        "    return target(a, b)\n"
    )
    assert [symbol for symbol, _lineno in _scan_shallow_wrapper_symbols("m", source)] == ["m:four_lines"]


def test_two_statement_body_does_not_count() -> None:
    source = (
        "def two_stmts(x):\n    y = x + 1\n    return target(y)\n\ndef two_calls(x):\n    first(x)\n    second(x)\n"
    )
    assert _scan_shallow_wrapper_symbols("m", source) == []


def test_return_of_non_call_does_not_count() -> None:
    source = (
        "def ret_literal():\n"
        "    return 42\n"
        "\n"
        "def ret_var(x):\n"
        "    return x\n"
        "\n"
        "def ret_binop(x, y):\n"
        "    return x + y\n"
        "\n"
        "def ret_bare():\n"
        "    return\n"
    )
    assert _scan_shallow_wrapper_symbols("m", source) == []


def test_symbol_keys_survive_line_moves() -> None:
    source = "def wrap(x):\n    return target(x)\n"
    moved = "\n\n\ndef unrelated():\n    return 1\n" + source
    original = _scan_shallow_wrapper_symbols("m", source)
    shifted = _scan_shallow_wrapper_symbols("m", moved)
    assert [symbol for symbol, _ in original] == [symbol for symbol, _ in shifted] == ["m:wrap"]
    assert [lineno for _, lineno in original] != [lineno for _, lineno in shifted]
    allowance = frozenset({"m:wrap"})
    assert _find_unlisted_wrappers(shifted, allowance) == []
    assert _find_stale_allowances(shifted, allowance) == []


def test_qualified_names_for_methods_and_nested_functions() -> None:
    source = (
        "class C:\n"
        "    def method(self, x):\n"
        "        return target(x)\n"
        "\n"
        "    def outer(self):\n"
        "        def inner(y):\n"
        "            return target(y)\n"
        "        return inner\n"
        "\n"
        "def outer():\n"
        "    def inner(x):\n"
        "        target(x)\n"
        "    return inner\n"
    )
    assert [symbol for symbol, _lineno in _scan_shallow_wrapper_symbols("m", source)] == [
        "m:C.method",
        "m:C.outer.inner",
        "m:outer.inner",
    ]


def test_module_name_strips_src_and_package_init() -> None:
    assert _module_name("src/holon_coherence/proxy/addon.py") == "holon_coherence.proxy.addon"
    assert _module_name("src/holon_coherence/proxy/__init__.py") == "holon_coherence.proxy"
    assert _module_name("scripts/pre_commit_check.py") == "scripts.pre_commit_check"


def test_unlisted_and_stale_allowances_detected() -> None:
    detected = [("m:kept", 3), ("m:added", 7)]
    allowance = frozenset({"m:kept", "m:removed"})
    assert _find_unlisted_wrappers(detected, allowance) == [
        "m:added (line 7): shallow wrapper not in SHALLOW_WRAPPER_ALLOWANCE"
    ]
    assert _find_stale_allowances(detected, allowance) == [
        "m:removed: allowance names a symbol that is no longer a shallow wrapper"
    ]
