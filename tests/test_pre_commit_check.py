from __future__ import annotations

import pathlib
import subprocess
from collections.abc import Callable
from typing import NoReturn

import pytest

from scripts.pre_commit_check import (
    BUDGET_CONFIG_REL_PATH,
    REPO_ROOT,
    _collect_files,
    _run_module_budget_check,
    _should_check_module_budgets,
    _to_repo_relative,
    check_content,
    get_staged_files,
    is_disallowed_path,
    main,
    mask_secret,
    scan_file,
)
from tests.recorder import Recorder


def test_is_disallowed_path() -> None:
    disallowed_scratch_paths = (
        "tmp/scratch.txt",
        "subdir/tmp/scratch.txt",
        "debug.log",
        "logs/server.log",
        "data.tmp",
        "sub/test.tmp",
        ".index/store.db",
        "nested/.index/rag_cache",
    )
    for path in disallowed_scratch_paths:
        assert is_disallowed_path(path)

    allowed_canonical_paths = (
        "src/holon_coherence/cli.py",
        "README.md",
        "tests/test_cli.py",
        "Makefile",
        "docs/audit_report.md",
    )
    for path in allowed_canonical_paths:
        assert not is_disallowed_path(path)


def test_mask_secret() -> None:
    sec = "AIza" + "1234567890abcdef"
    assert mask_secret(sec) == "AIza...cdef"
    assert mask_secret("short") == "****"


def test_check_content_detects_secrets() -> None:
    # why: secret-shaped strings are assembled at run time so the repository's own scanners do not flag this file
    google_key = "AIza" + "SyD1234567890abcdefghijklmnopqrstuvw"
    github_classic = "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz1234"
    github_pat = "github_pat_" + "1234567890abcdefghijklmnopqrstuvwxyz1234"
    openai_key = "sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"
    anthropic_key = "sk-ant-" + "1234567890abcdefghijklmnopqrstuvwxyz"

    content = f"""
    GOOGLE_KEY = "{google_key}"
    GITHUB_PAT = "{github_classic}"
    FINE_PAT = "{github_pat}"
    OPENAI = "{openai_key}"
    ANTHROPIC = "{anthropic_key}"
    """

    findings = check_content(content, filename="test_file.py")
    assert len(findings) == 5

    patterns = {f["pattern"] for f in findings}
    assert "Google AI API Key" in patterns
    assert "GitHub PAT (classic)" in patterns
    assert "GitHub PAT (fine-grained)" in patterns
    assert "OpenAI API Key" in patterns
    assert "Anthropic API Key" in patterns


def test_check_content_allows_exemptions() -> None:
    google_key = "AIza" + "SyD1234567890abcdefghijklmnopqrstuvw"
    content = f'GOOGLE_KEY = "{google_key}"  # holon:allow-secret\n'
    findings = check_content(content, filename="exempt.py")
    assert findings == []


def test_scan_file_detects_disallowed_path(tmp_path: pathlib.Path) -> None:
    disallowed_file = tmp_path / "scratch.tmp"
    disallowed_file.write_text("Clean content\n", encoding="utf-8")
    errors = scan_file(disallowed_file)
    assert len(errors) == 1
    assert "Disallowed ephemeral scratch path" in errors[0]


def test_scan_file_detects_secret(tmp_path: pathlib.Path) -> None:
    openai_key = "sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"
    secret_file = tmp_path / "config.py"
    secret_file.write_text(f'API_KEY = "{openai_key}"\n', encoding="utf-8")
    errors = scan_file(secret_file)
    assert len(errors) == 1
    assert "Potential secret credential detected" in errors[0]


def test_scan_file_clean(tmp_path: pathlib.Path) -> None:
    clean_file = tmp_path / "valid.py"
    clean_file.write_text('print("Hello world")\n', encoding="utf-8")
    errors = scan_file(clean_file)
    assert errors == []


def test_main_with_arguments(tmp_path: pathlib.Path) -> None:
    clean_file = tmp_path / "clean.py"
    clean_file.write_text('print("All good")\n', encoding="utf-8")

    openai_key = "sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"
    bad_file = tmp_path / "bad.py"
    bad_file.write_text(f'KEY = "{openai_key}"\n', encoding="utf-8")

    assert main([str(clean_file)]) == 0
    assert main([str(bad_file)]) == 1
    assert main([str(clean_file), str(bad_file)]) == 1


def test_main_empty_staged_files(monkeypatch: pytest.MonkeyPatch) -> None:
    get_staged = Recorder([])
    monkeypatch.setattr("scripts.pre_commit_check.get_staged_files", get_staged)
    assert main([]) == 0


def test_get_staged_files() -> None:
    files = get_staged_files()
    assert isinstance(files, list)


def test_to_repo_relative(tmp_path: pathlib.Path) -> None:
    assert _to_repo_relative("./src/holon_coherence/cli.py") == "src/holon_coherence/cli.py"
    assert _to_repo_relative(REPO_ROOT / "scripts/pre_commit_check.py") == "scripts/pre_commit_check.py"
    assert _to_repo_relative(tmp_path / "outside.py") is None


def test_should_check_module_budgets(tmp_path: pathlib.Path) -> None:
    assert _should_check_module_budgets(["README.md"], check_all=True)
    assert _should_check_module_budgets(["src/holon_coherence/cli.py"], check_all=False)
    assert _should_check_module_budgets(["scripts/check_module_budgets.py"], check_all=False)
    assert _should_check_module_budgets([str(REPO_ROOT / "scripts/pre_commit_check.py")], check_all=False)
    assert _should_check_module_budgets([BUDGET_CONFIG_REL_PATH], check_all=False)
    assert not _should_check_module_budgets(["README.md", "tests/test_pre_commit_check.py"], check_all=False)
    assert not _should_check_module_budgets([str(tmp_path / "outside.py")], check_all=False)


def test_run_module_budget_check_prints_notices_and_returns_errors(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    check = Recorder((["src/app/mod.py: 205 > 200 lines"], ["Ratchet notice: src/app/old.py"]))
    monkeypatch.setattr("scripts.check_module_budgets.check_repo_budgets", check)
    errors = _run_module_budget_check()
    assert check.calls == [((REPO_ROOT,), {})]
    assert errors == ["src/app/mod.py: 205 > 200 lines"]
    assert "Ratchet notice: src/app/old.py" in capsys.readouterr().out


def test_main_propagates_module_budget_failures_and_skips_unrelated(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    unrelated = tmp_path / "clean.py"
    unrelated.write_text('print("ok")\n', encoding="utf-8")
    with monkeypatch.context() as m:
        budget = Recorder(["budget failure"])
        m.setattr("scripts.pre_commit_check._run_module_budget_check", budget)
        assert main([str(unrelated)]) == 0
        assert budget.calls == []

    with monkeypatch.context() as m:
        m.setattr("scripts.pre_commit_check.scan_file", Recorder([]))
        budget = Recorder(["src/app/mod.py: 205 > 200 lines"])
        m.setattr("scripts.pre_commit_check._run_module_budget_check", budget)
        assert main(["src/app/mod.py"]) == 1
        assert budget.calls == [((), {})]
    assert "src/app/mod.py: 205 > 200 lines" in capsys.readouterr().out

    with monkeypatch.context() as m:
        m.setattr("scripts.pre_commit_check.scan_file", Recorder([]))
        budget = Recorder([])
        m.setattr("scripts.pre_commit_check._run_module_budget_check", budget)
        assert main([BUDGET_CONFIG_REL_PATH]) == 0
        assert budget.calls == [((), {})]


def _raise(exc: BaseException) -> Callable[..., NoReturn]:
    def raiser(*_args: object, **_kwargs: object) -> NoReturn:
        raise exc

    return raiser


def test_scan_file_skips_unreadable_file(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    unreadable = tmp_path / "config.py"
    unreadable.write_text(f'API_KEY = "{"sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"}"\n', encoding="utf-8")
    assert len(scan_file(unreadable)) == 1
    monkeypatch.setattr(pathlib.Path, "read_text", _raise(PermissionError("denied")))
    assert scan_file(unreadable) == []


def test_scan_file_propagates_unexpected_error(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "config.py"
    target.write_text("x = 1\n")
    monkeypatch.setattr(pathlib.Path, "read_text", _raise(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        scan_file(target)


@pytest.mark.parametrize(
    "exc",
    [subprocess.CalledProcessError(128, ["git", "ls-files"]), FileNotFoundError("git")],
)
def test_collect_files_all_without_git_lists_nothing(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    monkeypatch.setattr(subprocess, "run", _raise(exc))
    assert _collect_files(["--all"]) == ([], True)


def test_collect_files_all_propagates_unexpected_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", _raise(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        _collect_files(["--all"])
