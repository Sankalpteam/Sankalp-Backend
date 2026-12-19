"""How github_compare_repository_commits shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    What is being compared, then how far apart the two refs are, then the files that differ - one per
    line with their additions and deletions. "Five commits ahead" without the files says how much
    moved, not what changed.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not compare those refs.")

    base = str(result.get("base") or "")
    head = str(result.get("head") or "")
    ahead = int(result.get("ahead_by") or 0)
    behind = int(result.get("behind_by") or 0)
    files = result.get("files") or []

    lines = [f"{base} → {head}: {ahead} ahead, {behind} behind", ""]
    if not files:
        return "\n".join(lines).rstrip()

    lines.append(f"{len(files)} files changed:")
    for index, item in enumerate(files, start=1):
        path = str(item.get("filename") or "")
        added = item.get("additions") or 0
        removed = item.get("deletions") or 0
        lines.append(f"{index}. {path}  +{added} -{removed}")
    return "\n".join(lines)
