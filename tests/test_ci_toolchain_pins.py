import re
from pathlib import Path

import pytest

from tests.test_workflow_action_pins import VERIFIED_PINS

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
TEST_WORKFLOWS = ("test-unit.yml", "test-hygiene.yml", "test-integration.yml")
SETUP_UV = "astral-sh/setup-uv"
SETUP_UV_SHA = VERIFIED_PINS[SETUP_UV][0]

UV_PIN = re.compile(r"^\s*-\s*uv\s*=\s*(?P<version>\S+)\s*$", re.M)
SETUP_UV_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*astral-sh/setup-uv@(?P<sha>[0-9a-f]{40})\b")
VERSION_INPUT = re.compile(r"^\s*version:\s*['\"]?(?P<version>[^'\"\s#]+)")
STEP_START = re.compile(r"^\s*-\s+(?:name|uses):")
LOGIN_SHELL = re.compile(r"^\s*shell:.*\bbash\s+-el\b")
CONDA_MARKERS = ("setup-miniconda", "conda_pkgs_dir")

WELL_FORMED = f"""steps:
      - name: Set up uv
        uses: {SETUP_UV}@{SETUP_UV_SHA} # why: v10.4.2
        with:
          version: "0.12.13"
          enable-cache: true

      - name: Run
        shell: bash
        run: uv sync
"""


def environment_uv_version(text: str) -> str:
    versions = UV_PIN.findall(text)
    assert len(versions) == 1, f"expected exactly one uv= pin, found {versions}"
    return str(versions[0])


def _setup_uv_versions(lines: list[str], start: int) -> list[str]:
    versions: list[str] = []
    for line in lines[start + 1 :]:
        if STEP_START.match(line):
            break
        if (match := VERSION_INPUT.match(line)) is not None:
            versions.append(match["version"])
    return versions


def toolchain_violations(workflow_text: str, uv_version: str) -> list[str]:
    lines = workflow_text.splitlines()
    violations: list[str] = []
    setup_steps = [(index, match) for index, line in enumerate(lines) if (match := SETUP_UV_USES.match(line))]
    if len(setup_steps) != 1:
        violations.append(f"expected exactly one {SETUP_UV} step, found {len(setup_steps)}")
    for index, match in setup_steps:
        if match["sha"] != SETUP_UV_SHA:
            violations.append(f"line {index + 1}: {SETUP_UV} pinned to {match['sha']}, expected {SETUP_UV_SHA}")
        versions = _setup_uv_versions(lines, index)
        if versions != [uv_version]:
            violations.append(f"line {index + 1}: {SETUP_UV} version {versions}, expected [{uv_version!r}]")
    for line_no, line in enumerate(lines, start=1):
        if any(marker in line for marker in CONDA_MARKERS):
            violations.append(f"line {line_no}: conda provisioning: {line.strip()}")
        if LOGIN_SHELL.match(line):
            violations.append(f"line {line_no}: login shell: {line.strip()}")
    return violations


def test_environment_pins_uv() -> None:
    assert environment_uv_version((REPO_ROOT / "environment.yml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", TEST_WORKFLOWS)
def test_test_workflow_is_provisioned_by_pinned_setup_uv(name: str) -> None:
    uv_version = environment_uv_version((REPO_ROOT / "environment.yml").read_text(encoding="utf-8"))
    violations = toolchain_violations((WORKFLOWS / name).read_text(encoding="utf-8"), uv_version)
    assert violations == [], "\n".join(violations)


def test_violations_accept_well_formed_step() -> None:
    assert toolchain_violations(WELL_FORMED, "0.12.13") == []


def test_violations_reject_mismatched_uv_version() -> None:
    violations = toolchain_violations(WELL_FORMED.replace('"0.12.13"', '"0.0.1"'), "0.12.13")
    assert len(violations) == 1
    assert "version ['0.0.1']" in violations[0]


def test_violations_reject_missing_setup_uv_miniconda_and_login_shell() -> None:
    workflow = """steps:
      - name: Set up Miniconda
        uses: conda-incubator/setup-miniconda@fc2d68f6413eb2d87b895e92f8584b5b94a10167 # why: v3

      - name: Run
        shell: bash -el {0}
        run: uv sync
"""
    violations = toolchain_violations(workflow, "0.12.13")
    assert len(violations) == 3
    assert "expected exactly one" in violations[0]
    assert "conda provisioning" in violations[1]
    assert "login shell" in violations[2]


def test_environment_uv_version_rejects_missing_pin() -> None:
    with pytest.raises(AssertionError):
        environment_uv_version("dependencies:\n  - python=3.13\n")
