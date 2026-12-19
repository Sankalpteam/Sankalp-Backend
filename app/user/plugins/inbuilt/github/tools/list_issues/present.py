"""How github_list_assigned_issues shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count, then one issue per line: number, title, and the repository it belongs to - the repository
    matters here because this tool answers across all of them.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read your issues.")

    issues = result.get("issues") or []
    total = int(result.get("count") or len(issues))

    if not issues:
        return "You have no open issues assigned to you."

    lines = [f"{total} open issues assigned to you:", ""]
    for index, item in enumerate(issues, start=1):
        number = item.get("number") or 0
        title = str(item.get("title") or "")
        repo = str(item.get("repository") or "")
        lines.append(f"{index}. #{number} {title} ({repo})".rstrip())
    return "\n".join(lines)
