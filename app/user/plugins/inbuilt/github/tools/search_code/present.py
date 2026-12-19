"""How github_search_repository_code shows its answer."""

from __future__ import annotations

from typing import Any


def present(result: dict[str, Any]) -> str:
    """The answer as the person should read it.

    What was searched for and where, then one match per line. When nothing matched, saying so plainly is
    better than an empty list - and GitHub's own search does return nothing for some terms.
    """
    if not result.get("ok"):
        return str(result.get("message") or "I could not search that repository.")

    matches = result.get("matches") or []
    term = str(result.get("query") or "")
    repository = str(result.get("repository") or "")

    if not matches:
        return f'No matches for "{term}" in {repository}.'

    lines = [f'"{term}" in {repository} — {len(matches)} matches', ""]
    for index, item in enumerate(matches, start=1):
        path = str(item.get("path") or "")
        lines.append(f"{index}. {path}")
    return "\n".join(lines)
