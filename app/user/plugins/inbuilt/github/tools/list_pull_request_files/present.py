"""How github_list_pull_request_files shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    The pull request, then one file per line with what happened to it and how much moved. A file with no
    patch is renamed or binary, and saying so is better than an empty line.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not read that pull request.")

    files = result.get("files") or []
    number = result.get("number") or 0

    if not files:
        return f"Pull request #{number} changes no files."

    lines = [f"PR #{number} — {len(files)} files changed", ""]
    for index, item in enumerate(files, start=1):
        path = str(item.get("filename") or "")
        status = str(item.get("status") or "")
        added = item.get("additions") or 0
        removed = item.get("deletions") or 0
        lines.append(f"{index}. {path}  {status}  +{added} -{removed}")
    return "\n".join(lines)
