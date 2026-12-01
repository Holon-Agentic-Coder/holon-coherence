from __future__ import annotations

import argparse
from typing import Any

import pytest

import holon_coherence.commands.start as start_mod
from holon_coherence.settings import CoherenceSettings


def _run_handle_start(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    resolved: list[str] = []
    served: list[str] = []

    def fake_resolve(args: Any, initial_spec: str) -> tuple[str, None]:
        resolved.append(initial_spec)
        return initial_spec, None

    def fake_serve(args: Any, host_local_spec: str) -> None:
        served.append(host_local_spec)

    monkeypatch.setattr(start_mod, "_resolve_start_local_llm", fake_resolve)
    monkeypatch.setattr(start_mod, "is_in_container", lambda: True)
    monkeypatch.setattr(start_mod, "_serve_in_container", fake_serve)
    start_mod.handle_start(argparse.Namespace(local_llm_base=None))
    return resolved, served


def test_handle_start_passes_trimmed_settings_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", "  localhost:11434  ")
    assert _run_handle_start(monkeypatch) == (["localhost:11434"], ["localhost:11434"])


@pytest.mark.parametrize("raw", [None, "   "])
def test_handle_start_unset_or_blank_passes_empty_string(raw: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    if raw is None:
        monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
    else:
        monkeypatch.setenv("HOLON_HOST_LOCAL_HOSTS", raw)
    assert _run_handle_start(monkeypatch) == ([""], [""])


def test_handle_start_uses_injected_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOLON_HOST_LOCAL_HOSTS", raising=False)
    monkeypatch.setattr(
        start_mod.CoherenceSettings,
        "from_env",
        classmethod(lambda cls, environ=None: CoherenceSettings(host_local_hosts="127.0.0.1:8081")),
    )
    assert _run_handle_start(monkeypatch) == (["127.0.0.1:8081"], ["127.0.0.1:8081"])
