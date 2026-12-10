from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _never_persist_real_web_token(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[list[tuple[tuple[Any, ...], dict[str, Any]]]]:
    saved: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_save_web_token(*args: object, **kwargs: object) -> str:
        saved.append((args, kwargs))
        return str(kwargs.get("token_path") or "")

    environ_before_production_writes = dict(os.environ)
    monkeypatch.delenv("HOLON_COHERENCE_WEB", raising=False)
    monkeypatch.setattr("holon_coherence.commands.start.save_web_token", fake_save_web_token)
    yield saved
    os.environ.clear()
    os.environ.update(environ_before_production_writes)
