import re
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

VERIFIED_PINS: dict[str, tuple[str, str]] = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7"),
    "actions/cache": ("55cc8345863c7cc4c66a329aec7e433d2d1c52a9", "v6.1.0"),
    "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2"),
    "astral-sh/setup-uv": ("36300bab3f61b84e19f32b6bd26b7897f3c7e951", "v10.4.2"),
    "conda-incubator/setup-miniconda": ("be893c923ea9cf1cf7cd510fbdde27c7e18cbdcb", "v4.1.0"),
    "docker/setup-qemu-action": ("99012661954931238ded8c8b007157a8430204e1", "v4.4.0"),
    "docker/setup-buildx-action": ("f87e5991a6d7451dcb8d9637bfbc97413f497069", "v4"),
    "crazy-max/ghaction-github-runtime": ("878d8b7a6623bf7103d29f99dc61bf060c1253a5", "v4"),
    "docker/login-action": ("c94ce9fb468520275223c153574b00df6fe4bcc9", "v3"),
}

USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<quote>['\"]?)(?P<ref>[^\s'\"#]+)(?P=quote)\s*(?P<comment>#.*)?$")
PINNED_REF = re.compile(r"^(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?)@(?P<sha>[0-9a-f]{40})$")
TAG_COMMENT = re.compile(r"^#\s*(?:why:\s*)?(?P<tag>v\d+(?:\.\d+)*)\s*$")
LOCAL_REF_PREFIXES = ("./", "docker://")

CHECKOUT_SHA = VERIFIED_PINS["actions/checkout"][0]
OTHER_SHA = "0123456789abcdef0123456789abcdef01234567"


def _workflow_files() -> list[Path]:
    github = REPO_ROOT / ".github"
    paths = {
        *github.glob("workflows/*.yml"),
        *github.glob("workflows/*.yaml"),
        *github.glob("actions/*/action.yml"),
    }
    return sorted(path for path in paths if path.is_file())


def _third_party_refs(text: str) -> Iterator[tuple[int, str, str | None]]:
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = USES_LINE.match(line)
        if match is None or match["ref"].startswith(LOCAL_REF_PREFIXES):
            continue
        yield line_no, match["ref"], match["comment"]


def _ref_violation(ref: str, comment: str | None) -> str | None:
    if "@" not in ref:
        return "missing @ref"
    pinned = PINNED_REF.match(ref)
    if pinned is None:
        return "not pinned to a 40-hex sha"
    tag_match = TAG_COMMENT.match(comment.strip()) if comment else None
    if tag_match is None:
        return "missing version tag comment"
    verified = VERIFIED_PINS.get(pinned["action"])
    if verified is not None and verified != (pinned["sha"], tag_match["tag"]):
        return "sha/tag differs from verified pin"
    return None


def _pin_violations(text: str, rel_path: str) -> list[str]:
    violations: list[str] = []
    for line_no, ref, comment in _third_party_refs(text):
        reason = _ref_violation(ref, comment)
        if reason is not None:
            violations.append(f"{rel_path}:{line_no}: {ref}: {reason}")
    return violations


def test_every_third_party_action_is_sha_pinned() -> None:
    scanned = 0
    violations: list[str] = []
    for path in _workflow_files():
        text = path.read_text(encoding="utf-8")
        rel_path = path.relative_to(REPO_ROOT).as_posix()
        scanned += sum(1 for _ in _third_party_refs(text))
        violations.extend(_pin_violations(text, rel_path))
    assert scanned > 0
    assert violations == [], "\n".join(violations)


def test_every_verified_pin_is_used() -> None:
    used = {
        pinned["action"]
        for path in _workflow_files()
        for _, ref, _ in _third_party_refs(path.read_text(encoding="utf-8"))
        if (pinned := PINNED_REF.match(ref)) is not None
    }
    assert sorted(set(VERIFIED_PINS) - used) == []


@pytest.mark.parametrize(
    "line",
    [
        "      - uses: actions/checkout@v7 # why: v7",
        "      - uses: actions/checkout@main",
        "      - uses: actions/checkout@3d3c42e # why: v7",
        f"      - uses: actions/checkout@{CHECKOUT_SHA}",
        f"      - uses: actions/checkout@{OTHER_SHA} # why: v7",
        f"      - uses: actions/checkout@{CHECKOUT_SHA} # why: v6",
        "      - uses: actions/checkout",
    ],
)
def test_pin_violations_flag_unpinned_or_mismatched_refs(line: str) -> None:
    assert len(_pin_violations(f"steps:\n{line}\n", "wf.yml")) == 1


@pytest.mark.parametrize(
    "line",
    [
        f"      - uses: actions/checkout@{CHECKOUT_SHA} # why: v7",
        f"        uses: 'actions/checkout@{CHECKOUT_SHA}' # why: v7",
        f'        uses: "actions/checkout@{CHECKOUT_SHA}" # why: v7',
        f"      - uses: actions/checkout@{CHECKOUT_SHA} # v7",
        f"      - uses: example/unverified-action@{OTHER_SHA} # why: v1.2.3",
        "      - uses: ./.github/actions/docker-pull",
        "      - uses: docker://alpine:3",
    ],
)
def test_pin_violations_accept_pinned_and_local_refs(line: str) -> None:
    assert _pin_violations(f"steps:\n{line}\n", "wf.yml") == []
