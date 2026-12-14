from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import check_self_explaining as checker

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_module_docstring_is_detected() -> None:
    assert (1, "docstring") in checker.check_python('"module intent"\n')


def test_class_and_function_docstrings_are_detected() -> None:
    source = (
        'class Widget:\n    """shape helper"""\n\n'
        '    def spin(self) -> None:\n        """rotate"""\n        return None\n'
    )
    assert checker.check_python(source) == [(2, "docstring"), (5, "docstring")]


def test_prose_comment_is_detected() -> None:
    findings = checker.check_python("x = 1  # this adds one to x\n")
    assert (1, "comment") in findings


def test_why_comment_is_permitted() -> None:
    assert checker.check_python("# why: the fixture pins clock skew\nx = 1\n") == []


def test_shebang_and_encoding_declaration_are_permitted() -> None:
    source = "#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\nx = 1\n"
    assert checker.check_python(source) == []


def test_machine_directives_are_permitted() -> None:
    source = (
        "x = 1  # noqa: E501\ny = 2  # type: ignore[assignment]\n"
        "# pragma: no cover\n# fmt: off\n# shellcheck disable=SC2086\n"
    )
    assert checker.check_python(source) == []


def test_shebang_on_later_line_is_not_permitted() -> None:
    assert (2, "comment") in checker.check_python("x = 1\n#!/usr/bin/env python3\n")


def test_line_based_prose_comment_is_detected() -> None:
    assert (1, "comment") in checker.check_line_based("echo hi # prints a greeting\n")


def test_line_based_permits_why_and_machine_comments() -> None:
    source = "# why: the probe mirrors the real invocation\n# shellcheck disable=SC2086\n# syntax=docker/dockerfile:1\n"
    assert checker.check_line_based(source) == []


def test_line_based_comment_inside_quotes_is_not_a_comment() -> None:
    assert checker.check_line_based('echo "a # b" # why: literal hash stays inside quotes\n') == []


def test_escaped_double_quote_does_not_close_the_string() -> None:
    assert checker.check_line_based('echo "a \\" #b c\\" done\n') == []


def test_shell_parameter_expansion_is_not_a_comment() -> None:
    assert checker.check_line_based("while [[ $# -gt 0 ]]; do\n") == []


def test_makefile_comment_is_checked() -> None:
    source = "# why: recursion stays inside the dry run\nall: build\n"
    assert checker.check_line_based(source) == []


def test_classify_covers_the_expected_file_kinds() -> None:
    assert checker._classify("src/pkg/mod.py") == "python"
    assert checker._classify("build_image.sh") == "line"
    assert checker._classify("Makefile") == "line"
    assert checker._classify("config/config.mk") == "line"
    assert checker._classify("Dockerfile") == "line"
    assert checker._classify("pyproject.toml") == "line"
    assert checker._classify(".github/workflows/test-hygiene.yml") == "line"
    assert checker._classify("environment.yml") is None
    assert checker._classify("README.md") is None


def test_shebang_kind_detects_extensionless_shell_scripts(tmp_path: Path) -> None:
    script = tmp_path / "hook"
    script.write_text("#!/usr/bin/env sh\nset -eu\n")
    assert checker._shebang_kind(script) == "line"
    plain = tmp_path / "notes"
    plain.write_text("hello\n")
    assert checker._shebang_kind(plain) is None


def test_main_reports_a_diagnostic_outside_a_git_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(128, "git ls-files", stderr=b"fatal: not a git repository")

    monkeypatch.setattr(checker.subprocess, "run", fail)
    assert checker.main(["--root", str(tmp_path)]) == 2
    assert "fatal: not a git repository" in capsys.readouterr().err


def test_scan_skips_excluded_trees(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for rel in ("docs/guide.md", "plans/p.md", "executions/e.md", "holon-knowledge/k.md"):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# a prose heading in an excluded tree\n")
    kept = tmp_path / "src" / "mod.py"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text('"""module intent"""\n')
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    assert checker.scan(tmp_path) == [("src/mod.py", [(1, "docstring")])]


def test_repository_tree_is_self_explaining() -> None:
    assert checker.scan(REPO_ROOT) == []
