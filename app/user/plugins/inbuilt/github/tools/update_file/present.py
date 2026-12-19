"""How github_update_file shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    What was committed, where, and the commit that carries it. "Updated" alone leaves the person to go
    and find out what changed.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not commit that file.")

    path = str(result.get("path") or "")
    repository = str(result.get("repository") or "")
    branch = str(result.get("branch") or "")
    sha = str(result.get("commit_sha") or "")[:7]

    where = f" to {branch}" if branch else ""
    tail = f" ({sha})" if sha else ""
    line = f"Committed {path} to {repository}{where}{tail}."
    sha_full = str(result.get("commit_sha") or "")
    link = f"https://github.com/{repository}/commit/{sha_full}" if repository and sha_full else ""
    return f"{line}\n{link}" if link else line
