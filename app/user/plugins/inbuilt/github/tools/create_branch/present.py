"""How github_create_branch shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    What was created and where it points. "Done" alone leaves the person to go and check which branch
    they now have.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not create that branch.")

    branch = str(result.get("branch") or "")
    repository = str(result.get("repository") or "")
    source = str(result.get("from_ref") or "")
    link = f"https://github.com/{repository}/tree/{branch}" if repository and branch else ""
    line = f"Branch {branch} created in {repository}, from {source}."
    return f"{line}\n{link}" if link else line
