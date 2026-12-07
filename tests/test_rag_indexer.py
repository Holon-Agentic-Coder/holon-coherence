from __future__ import annotations

import builtins
import logging
from pathlib import Path
from typing import Any

import pytest

from holon_coherence.experimental.rag_indexer import RAGCodebaseIndexer

EXCLUDED_DIRS = (".git", ".venv", "__pycache__", "node_modules", "build", ".idea")
INDEXED_SUFFIXES = (".py", ".md", ".json", ".yml", ".yaml", ".toml", ".sh", ".hcl")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_indexes_allowed_extensions_only(tmp_path: Path) -> None:
    for suffix in INDEXED_SUFFIXES:
        _write(tmp_path / f"file{suffix}", f"line one\nline {suffix}\n")
    _write(tmp_path / "skip.txt", "nope")
    _write(tmp_path / "skip.cfg", "nope")
    indexer = RAGCodebaseIndexer(str(tmp_path))
    assert sorted(indexer.file_index) == sorted(f"file{suffix}" for suffix in INDEXED_SUFFIXES)
    assert indexer.file_index["file.md"] == ["line one", "line .md"]


def test_skips_excluded_directories(tmp_path: Path) -> None:
    for name in EXCLUDED_DIRS:
        _write(tmp_path / name / "inner.py", "def hidden():\n    pass\n")
    _write(tmp_path / "pkg" / "sub" / "mod.py", "def visible():\n    pass\n")
    indexer = RAGCodebaseIndexer(str(tmp_path))
    rel = str(Path("pkg") / "sub" / "mod.py")
    assert list(indexer.file_index) == [rel]
    assert indexer.symbol_map == {"visible": [{"file": rel, "line": 1, "type": "function"}]}


def test_python_symbols_and_invalid_python(tmp_path: Path) -> None:
    _write(tmp_path / "a.py", "class Thing:\n    def method(self):\n        pass\n\nasync def run():\n    pass\n")
    _write(tmp_path / "broken.py", "def (:\n")
    _write(tmp_path / "notes.md", "def not_python():\n")
    indexer = RAGCodebaseIndexer(str(tmp_path))
    assert indexer.file_index["broken.py"] == ["def (:"]
    assert indexer.symbol_map["Thing"] == [{"file": "a.py", "line": 1, "type": "class"}]
    assert indexer.symbol_map["method"] == [{"file": "a.py", "line": 2, "type": "function"}]
    assert indexer.symbol_map["run"] == [{"file": "a.py", "line": 5, "type": "function"}]
    assert "not_python" not in indexer.symbol_map


@pytest.mark.parametrize("error", [OSError("disk gone"), ValueError("bad value")])
def test_read_failure_is_logged_and_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    _write(tmp_path / "bad.py", "def bad():\n    pass\n")
    _write(tmp_path / "good.py", "def good():\n    pass\n")
    real_open = builtins.open

    def flaky_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        if str(file).endswith("bad.py"):
            raise error
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", flaky_open)
    with caplog.at_level(logging.DEBUG, logger="holon_coherence.experimental.rag_indexer"):
        indexer = RAGCodebaseIndexer(str(tmp_path))
    assert list(indexer.file_index) == ["good.py"]
    assert list(indexer.symbol_map) == ["good"]
    records = [r for r in caplog.records if r.name == "holon_coherence.experimental.rag_indexer"]
    assert [r.levelno for r in records] == [logging.DEBUG]
    assert records[0].msg == "Failed to index file %s: %s"
    assert records[0].args == ("bad.py", error)


def test_rebuild_clears_previous_state(tmp_path: Path) -> None:
    _write(tmp_path / "old.py", "def old():\n    pass\n")
    indexer = RAGCodebaseIndexer(str(tmp_path))
    (tmp_path / "old.py").unlink()
    _write(tmp_path / "new.yaml", "key: value\n")
    indexer.build_index()
    assert indexer.file_index == {"new.yaml": ["key: value"]}
    assert indexer.symbol_map == {}
