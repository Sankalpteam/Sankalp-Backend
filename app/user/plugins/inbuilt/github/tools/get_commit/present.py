"""How github_get_commit shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    The commit first - short sha, author, date, message - then the files it touched, one per line with
    their additions and deletions. A commit is a change to files, and a summary that omits them is a
    summary of half the commit.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read that commit.")

    # The tool returns the commit's fields at the top level; this looked for them under "commit" and
    # found nothing, so the answer was empty. The nested shape is accepted too, for a caller that wraps.
    commit = result.get("commit") or result
    sha = str(commit.get("sha") or "")[:7]
    author = str(commit.get("author") or "")
    date = str(commit.get("date") or "")[:10]
    message = str(commit.get("message") or "")

    lines = [f"{sha}  {author}  {date}".rstrip(), message, ""]

    files = commit.get("files") or []
    if files:
        lines.append(f"{len(files)} files changed:")
        for index, item in enumerate(files, start=1):
            path = str(item.get("filename") or "")
            added = item.get("additions") or 0
            removed = item.get("deletions") or 0
            lines.append(f"{index}. {path}  +{added} -{removed}")
    return "\n".join(lines).rstrip()
