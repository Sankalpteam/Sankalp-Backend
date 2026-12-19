"""How github_list_repository_commits shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    A count, then one commit per line: short sha, date, first line of the message. The date is there so
    the order can be checked - the list is GitHub's, newest first, and nothing here re-sorts it.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read the commits.")

    commits = result.get("commits") or []
    total = int(result.get("count") or len(commits))
    repository = str(result.get("repository") or "")

    if not commits:
        return f"{repository} has no commits."

    lines = [f"{total} commits in {repository}:", ""]
    for index, item in enumerate(commits, start=1):
        sha = str(item.get("sha") or "")[:7]
        date = str(item.get("date") or "")[:10]
        message = str(item.get("message") or "")
        lines.append(f"{index}. {sha} {date} {message}".rstrip())
    return "\n".join(lines)
