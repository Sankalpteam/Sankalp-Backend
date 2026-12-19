"""What github_list_assigned_issues accepts."""

from __future__ import annotations

from typing import Any


def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    No repository: GitHub answers this one for the account, and each result carries its own
    repository. There is nothing to look up and nothing to resolve.
    """
    try:
        page = int(arguments.get("page") or 1)
        per_page = int(arguments.get("per_page") or 100)
    except (TypeError, ValueError) as exc:
        raise ValueError("page and per_page must be whole numbers") from exc

    return {"page": max(1, page), "per_page": max(1, min(100, per_page))}
