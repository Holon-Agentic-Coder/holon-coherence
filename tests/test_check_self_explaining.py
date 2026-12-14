from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.check_self_explaining import _find_toml_comment_violations, main

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_toml_checker_flags_disallowed_comments() -> None:
    bad = "[tool.x]\n# explanatory comment\n[tool.y]\nvalue = 1 # inline reason\npinned = 2 # why: upstream pins it\n"
    assert _find_toml_comment_violations(bad, "pyproject.toml") == [
        "pyproject.toml:2: disallowed comment: # explanatory comment",
        "pyproject.toml:4: disallowed inline comment: # inline reason",
    ]


def test_toml_checker_accepts_why_and_directive_comments() -> None:
    good = '# why: the version is pinned upstream\n[project]\nname = "x" # why: the name is contractual\n'
    assert _find_toml_comment_violations(good, "pyproject.toml") == []


def test_toml_checker_ignores_hash_inside_quoted_values() -> None:
    quoted = '[tool.x]\nvalue = "a # b" # why: the hash lives inside a string\n'
    assert _find_toml_comment_violations(quoted, "pyproject.toml") == []


def test_toml_checker_ignores_hash_lines_inside_multiline_strings() -> None:
    multi = '[tool.x]\nbio = """\n# not a comment\nstill text"""\nafter = 1 # plain reason\n'
    assert _find_toml_comment_violations(multi, "pyproject.toml") == [
        "pyproject.toml:5: disallowed inline comment: # plain reason",
    ]


def test_toml_checker_ignores_multiline_literal_string_content() -> None:
    multi = "[tool.x]\nbio = '''\n# plain text inside the literal multiline string\n'''\n"
    assert _find_toml_comment_violations(multi, "pyproject.toml") == []


def test_repo_root_cli_exit_code_is_zero() -> None:
    assert main([]) == 0


def test_cli_exit_code_reflects_violations(tmp_path: Path) -> None:
    toml_path = tmp_path / "pyproject.toml"
    toml_path.write_text("# explanatory\n[tool.x]\n", encoding="utf-8")
    assert main(["--root", tmp_path.as_posix()]) == 1
    toml_path.write_text("# why: reserved for the real config\n[tool.x]\n", encoding="utf-8")
    assert main(["--root", tmp_path.as_posix()]) == 0


def test_cli_subprocess_exit_code_on_repo() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/check_self_explaining.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
