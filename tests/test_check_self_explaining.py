from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.check_self_explaining import _find_toml_comment_violations, collect_violations, main

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_self_explaining.py"


def _run_cli(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--root", str(root)], capture_output=True, text=True, check=False
    )


def test_toml_scanner_flags_disallowed_comments() -> None:
    bad = "[tool.demo]\n# explanatory note\nkey = 1  # inline whyless note\n"
    assert _find_toml_comment_violations(bad, "demo.toml") == [
        "demo.toml:2: disallowed comment: # explanatory note",
        "demo.toml:3: disallowed inline comment: # inline whyless note",
    ]


def test_toml_scanner_allows_why_comments_and_build_directives() -> None:
    good = (
        "# why: the version pin is owned upstream\n"
        "[tool.demo]\n"
        "key = 1  # why: pinned value\n"
        "# shellcheck disable=SC2086\n"
    )
    assert _find_toml_comment_violations(good, "demo.toml") == []


def test_toml_scanner_ignores_lines_inside_triple_quoted_strings() -> None:
    source = 'note = """\n# explanatory text inside a literal\nother = 2  # also inside\n"""\nkey = 3\n'
    assert _find_toml_comment_violations(source, "demo.toml") == []


def test_cli_exits_zero_on_a_clean_tree(tmp_path: Path) -> None:
    (tmp_path / "clean.py").write_text("value = 1\n", encoding="utf-8")
    assert main(["--root", str(tmp_path)]) == 0
    result = _run_cli(tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""


def test_cli_exits_one_and_lists_violations(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text('"""module doc"""\nvalue = 1\n', encoding="utf-8")
    assert main(["--root", str(tmp_path)]) == 1
    result = _run_cli(tmp_path)
    assert result.returncode == 1
    assert "bad.py:1: docstring on Module" in result.stdout


def test_cli_reports_malformed_python_as_a_violation_instead_of_crashing(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def (:\n", encoding="utf-8")
    assert main(["--root", str(tmp_path)]) == 1
    result = _run_cli(tmp_path)
    assert result.returncode == 1
    assert "broken.py" in result.stdout


def test_whole_repository_is_self_explaining() -> None:
    assert collect_violations() == []
