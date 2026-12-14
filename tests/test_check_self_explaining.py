from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.check_self_explaining import _find_toml_comment_violations, main
from scripts.self_explaining_js import (
    _collect_js_violations,
    _find_html_js_violations,
    _find_js_comment_violations,
)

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


def test_js_checker_flags_disallowed_comments() -> None:
    bad = "const a = 1; // explanatory\nlet b = 2;\n/* block note */\n"
    assert _find_js_comment_violations(bad, "app.js") == [
        "app.js:1: disallowed JS comment: // explanatory",
        "app.js:3: disallowed JS comment: /* block note */",
    ]


def test_js_checker_accepts_why_and_eslint_directives() -> None:
    good = "// why: pinned for reproducibility\nconst a = 1; // eslint-disable-line no-unused-vars\n"
    assert _find_js_comment_violations(good, "app.js") == []


def test_js_checker_ignores_comment_like_text_in_strings_and_urls() -> None:
    quoted = "const url = \"http://example.com/a//b\";\nconst path = '/tmp/x/*y';\n"
    assert _find_js_comment_violations(quoted, "app.js") == []


def test_js_checker_ignores_regex_literals() -> None:
    regexes = "const re = /a\\/\\/b/;\nif (x) return /https?:\\/\\//.test(x);\n"
    assert _find_js_comment_violations(regexes, "app.js") == []


def test_js_checker_flags_comments_after_division_following_postfix_increment() -> None:
    division = "let i = 0;\nconst x = y++ / 2;\nlet t = 3; // explanatory\n"
    assert _find_js_comment_violations(division, "app.js") == [
        "app.js:3: disallowed JS comment: // explanatory",
    ]


def test_js_checker_keeps_line_numbers_after_multiline_template_literals() -> None:
    template = "const a = `line one\nline two\nline three`;\nlet t = 1;\n// explanatory\n"
    assert _find_js_comment_violations(template, "app.js") == [
        "app.js:5: disallowed JS comment: // explanatory",
    ]


def test_html_checker_flags_script_comments_and_ignores_markup() -> None:
    page = "<html>\n<!-- html comment -->\n<script>\nlet a = 1; // explanatory\n</script>\n</html>\n"
    assert _find_html_js_violations(page, "page.html") == [
        "page.html:4: disallowed JS comment: // explanatory",
    ]


def test_dashboard_html_has_no_js_findings() -> None:
    rel = "src/holon_coherence/proxy/dashboard.html"
    source = (REPO_ROOT / rel).read_text(encoding="utf-8")
    assert _find_html_js_violations(source, rel) == []


def test_repo_wide_js_collection_has_no_findings() -> None:
    assert _collect_js_violations(REPO_ROOT) == []


def test_cli_subprocess_exit_code_on_repo() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/check_self_explaining.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
