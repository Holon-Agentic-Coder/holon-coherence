from __future__ import annotations

import importlib.resources
import os
import subprocess
from pathlib import Path
from typing import Any, NoReturn

from holon_coherence.command_errors import CommandExit

DOCKER_BUILD_TIMEOUT_SECONDS = 600
DOCKER_TAG_TIMEOUT_SECONDS = 30
GHCR_IMAGE_PREFIX = "ghcr.io/holon-agentic-coder"


def resolve_build_context(start_path: str | os.PathLike[str] | None = None) -> tuple[str, str]:
    if start_path is not None:
        anchor = Path(start_path).resolve()
    else:
        try:
            pkg_root = importlib.resources.files("holon_coherence")
            anchor = Path(str(pkg_root)).resolve()
        except (ModuleNotFoundError, TypeError, OSError):
            anchor = Path(__file__).resolve()
    base = anchor if anchor.is_dir() else anchor.parent
    for candidate in (base, *base.parents):
        candidate_str = str(candidate)
        pyproject_path = os.path.join(candidate_str, "pyproject.toml")
        dockerfile_path = os.path.join(candidate_str, "Dockerfile")
        if os.path.exists(pyproject_path) and os.path.exists(dockerfile_path):
            return candidate_str, dockerfile_path
    raise FileNotFoundError(
        f"Could not locate repository root containing pyproject.toml and Dockerfile starting from {base}"
    )


def _exit_with_error(message: str) -> NoReturn:
    raise CommandExit(1, message)


def _run_or_exit(cmd: list[str], timeout: int, timeout_message: str, **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    try:
        return subprocess.run(cmd, timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired:
        _exit_with_error(timeout_message)


def _image_present(image: str) -> bool:
    img_check = subprocess.run(
        ["docker", "image", "inspect", image],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return img_check.returncode == 0


def _build_image(image: str, repo_root: str, dockerfile: str) -> None:
    print(f"🔨 Building Docker image '{image}' from {dockerfile}...")
    build_res = _run_or_exit(
        ["docker", "build", "-t", image, repo_root],
        DOCKER_BUILD_TIMEOUT_SECONDS,
        f"Error: Docker build timed out after {DOCKER_BUILD_TIMEOUT_SECONDS}s. "
        "Check your Docker daemon or network connection.",
    )
    if build_res.returncode != 0:
        _exit_with_error(f"Error: Failed to build Docker image '{image}'.")


def _pull_and_tag_from_ghcr(image: str) -> None:
    ghcr_img = f"{GHCR_IMAGE_PREFIX}/{image}"
    print(f"📥 Attempting pull from {ghcr_img}...")
    ghcr_res = _run_or_exit(
        ["docker", "pull", ghcr_img],
        DOCKER_BUILD_TIMEOUT_SECONDS,
        f"Error: Docker pull from GHCR timed out after {DOCKER_BUILD_TIMEOUT_SECONDS}s.",
    )
    if ghcr_res.returncode != 0:
        _exit_with_error(
            f"Error: Could not find or pull Docker image '{image}' or '{ghcr_img}'.\n"
            "Please verify your network connection or build the image locally."
        )
    tag_res = _run_or_exit(
        ["docker", "tag", ghcr_img, image],
        DOCKER_TAG_TIMEOUT_SECONDS,
        f"Error: Docker tag timed out after {DOCKER_TAG_TIMEOUT_SECONDS}s.",
    )
    if tag_res.returncode != 0:
        _exit_with_error(f"Error: Failed to tag Docker image '{ghcr_img}' as '{image}'.")


def _pull_image(image: str) -> None:
    print(f"📥 Pulling Docker image '{image}'...")
    pull_res = _run_or_exit(
        ["docker", "pull", image],
        DOCKER_BUILD_TIMEOUT_SECONDS,
        f"Error: Docker pull timed out after {DOCKER_BUILD_TIMEOUT_SECONDS}s.",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if pull_res.returncode == 0:
        return
    if "/" not in image:
        _pull_and_tag_from_ghcr(image)
        return
    _exit_with_error(
        f"Error: Could not find or pull Docker image '{image}'.\n"
        "Please verify your network connection or build the image locally."
    )


def ensure_docker_image(image: str, rebuild: bool = False) -> None:
    if not rebuild and _image_present(image):
        return

    try:
        repo_root, dockerfile = resolve_build_context()
    except FileNotFoundError:
        repo_root, dockerfile = None, None
    if repo_root is not None and dockerfile is not None:
        _build_image(image, repo_root, dockerfile)
    else:
        _pull_image(image)
