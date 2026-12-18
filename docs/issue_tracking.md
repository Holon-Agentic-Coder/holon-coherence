# Issue tracking with GitHub Issues

Work items for `holon-coherence` live in GitHub Issues, not in the git tree. This document explains how a work item is
referenced, labeled, linked and maintained so that commits, pull requests and the planning flow all agree on the same
conventions.

---

## Where work items live

Issue data lives in GitHub, outside the repository. Nothing tracker-related is committed to the git tree: the repository
holds only source, documentation, tests and planning artifacts produced by the flow. GitHub Issues is the single
source of truth for what needs doing, what is in progress and what is done.

---

## Referencing work

Reference a work item as `#N` in commit messages and pull request text, where `N` is the issue number on this
repository. In a pull request body:

- `Closes #N` closes the issue automatically when the pull request merges into the default branch.
- `Refs #N` references the issue without closing it.

Use `Closes #N` when the pull request completes the work item, and `Refs #N` for partial or supporting work so the
issue stays open until the final change lands.

---

## Type and priority

Every issue carries exactly one type label and exactly one priority label:

- Type: `type:bug`, `type:feature` or `type:task`.
- Priority: `priority:P0`, `priority:P1`, `priority:P2` or `priority:P3`, where `priority:P0` is the highest and
  `priority:P3` the lowest.

The label set itself is configured and applied by maintainers through GitHub repository settings; the conventions above
are what every contributor and every automated flow assumes when reading or writing issue metadata.

---

## Dependencies

GitHub's native issue dependencies express how work items relate: blocked by, blocking, and sub-issues. Dependency data
lives in GitHub alongside the issues themselves, never in a file in the repository. Use sub-issues to split a large
work item into child items, and blocked-by / blocking links to record ordering constraints between items.

---

## Who talks to GitHub Issues

Only the host-side flow engine reads and writes GitHub Issues. Role agents inside containers receive the work they must
do through the intent they are handed; they never call the issue tracker directly and therefore need neither the
`gh` CLI nor an issue token to do issue work. Issue edits made by maintainers never require a repository change.

---

## Change path

Source changes land only through the planned flow and its reviewed merges. Editing an issue — retitling it, adding a
label, recording a dependency — never touches the repository. Repository content that guides issue usage (this
document, `AGENTS.md`) changes through the same planned flow as any other source change, with a test pinning the
conventions against drift.

---

## Related documents

- [README.md](../README.md)
