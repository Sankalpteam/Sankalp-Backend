"""How github_merge_pull_request shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    Which pull request, which method, and whether it merged. GitHub answers 200 for a pull request it
    did not merge, so the merged flag is what the sentence is built on - not the status code.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not merge that pull request.")

    number = result.get("number") or 0
    method = str(result.get("method") or "merge")
    merged = bool(result.get("merged"))
    repository = str(result.get("repository") or "")
    link = f"https://github.com/{repository}/pull/{number}" if repository and number else ""
    line = f"PR #{number} merged ({method})." if merged else f"PR #{number} was not merged."
    return f"{line}\n{link}" if link else line
