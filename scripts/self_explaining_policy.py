from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "plans",
        "executions",
        "docs",
        "holon-knowledge",
        "holon-config",
        "tmp",
        "scratch",
        "build",
        "dist",
        "venv",
        "env",
        "ENV",
        ".sandbox",
        ".holon",
        ".holon-cache",
    }
)

ALLOWED_PYTHON_COMMENT_PREFIXES = (
    "# noqa",
    "# type: ignore",
    "# pragma: no cover",
    "# pyright:",
    "# mypy:",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

ALLOWED_BUILD_DIRECTIVE_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
)

ALLOWED_OWN_LINE_COMMENT_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

ALLOWED_YAML_INLINE_COMMENT_PREFIXES = (
    "# syntax=",
    "# escape=",
    "# check=",
    "# shellcheck ",
    "# -*-",
    "# vim:",
    "# SPDX-License-Identifier:",
    "# why: ",
)

YAML_BLOCK_SCALAR_MARKERS = frozenset({"|", "|-", "|+", ">", ">-", ">+"})


def _walk_repo_files(root: Path = REPO_ROOT) -> Iterator[tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        base = Path(dirpath)
        for filename in sorted(filenames):
            path = base / filename
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _discover_python_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    python_files = [rel for path, rel in _walk_repo_files(root) if path.suffix == ".py"]
    return tuple(sorted(python_files))


def _is_build_or_shell_file(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("Makefile")
        or name.startswith("Dockerfile")
        or path.suffix in {".mk", ".sh"}
        or name == "docker-bake.hcl"
    )


def _discover_build_and_shell_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    build_files = [rel for path, rel in _walk_repo_files(root) if _is_build_or_shell_file(path)]
    return tuple(sorted(build_files))


def _discover_github_yaml_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    discovered: list[str] = []
    for subdir in (root / ".github" / "workflows", root / ".github" / "actions"):
        if not subdir.exists():
            continue
        for path in subdir.rglob("*"):
            if path.is_file() and path.suffix in {".yml", ".yaml"}:
                discovered.append(path.relative_to(root).as_posix())
    return tuple(sorted(discovered))


def _discover_toml_files(root: Path = REPO_ROOT) -> tuple[str, ...]:
    toml_files = [rel for path, rel in _walk_repo_files(root) if path.suffix == ".toml"]
    return tuple(sorted(toml_files))
