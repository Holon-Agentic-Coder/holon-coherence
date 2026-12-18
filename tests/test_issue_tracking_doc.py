from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = REPO_ROOT / "docs" / "issue_tracking.md"
AGENTS_PATH = REPO_ROOT / "AGENTS.md"

EXPECTED_SECTIONS: tuple[str, ...] = (
    "Where work items live",
    "Referencing work",
    "Type and priority",
    "Dependencies",
    "Who talks to GitHub Issues",
    "Change path",
)

EXPECTED_LABELS: tuple[str, ...] = (
    "type:bug",
    "type:feature",
    "type:task",
    "priority:P0",
    "priority:P1",
    "priority:P2",
    "priority:P3",
)


def section_titles(text: str) -> list[str]:
    titles: list[str] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("## "):
            titles.append(line[len("## ") :].strip())
    return titles


def test_issue_tracking_doc_has_expected_sections_in_order() -> None:
    actual = section_titles(DOC_PATH.read_text(encoding="utf-8"))
    expected = [*EXPECTED_SECTIONS, "Related documents"]
    assert actual == expected, f"expected {expected} but got {actual}"


def test_issue_tracking_doc_names_every_type_and_priority_label() -> None:
    text = DOC_PATH.read_text(encoding="utf-8")
    missing = [label for label in EXPECTED_LABELS if label not in text]
    assert missing == [], f"{DOC_PATH.name} is missing labels: {missing}"


def test_issue_tracking_doc_references_close_and_refs_keywords() -> None:
    text = DOC_PATH.read_text(encoding="utf-8")
    assert "Closes #" in text, f"{DOC_PATH.name} must document the Closes # keyword"
    assert "Refs #" in text, f"{DOC_PATH.name} must document the Refs # keyword"
    assert "default branch" in text, f"{DOC_PATH.name} must explain default-branch closing behavior"


def test_agents_guide_links_issue_tracking_doc() -> None:
    text = AGENTS_PATH.read_text(encoding="utf-8")
    assert "docs/issue_tracking.md" in text, f"{AGENTS_PATH.name} must link {DOC_PATH.name}"
    titles = section_titles(text)
    assert "Work Items" in titles, f"{AGENTS_PATH.name} must have a 'Work Items' section"
    invariant_titles = [title for title in titles if title.endswith("Behavioral Invariants")]
    assert invariant_titles, f"{AGENTS_PATH.name} must keep the Behavioral Invariants section, got {titles}"
    assert titles.index("Work Items") < titles.index(invariant_titles[0]), (
        f"{AGENTS_PATH.name}: 'Work Items' must precede 'Behavioral Invariants'"
    )


def test_issue_tracking_doc_is_not_vacuous() -> None:
    synthetic = "# Title\n\n## Alpha\n\ntext\n\n```\n## Not a heading\n```\n\n## Beta\n\ntail\n"
    assert section_titles(synthetic) == ["Alpha", "Beta"]
    assert section_titles("no headings here\njust prose\n") == []
