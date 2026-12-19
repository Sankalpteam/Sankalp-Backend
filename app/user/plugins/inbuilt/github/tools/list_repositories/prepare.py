"""What github_list_repositories accepts."""

from __future__ import annotations

from typing import Any


def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with.

    No repository: this tool lists the ones the account can see, so there is nothing to look up. A
    number that is not a number is answered as a number, not as a crash.
    """
    try:
        page = int(arguments.get("page") or 1)
        per_page = int(arguments.get("per_page") or 100)
    except (TypeError, ValueError) as exc:
        raise ValueError("page and per_page must be whole numbers") from exc

    return {"page": max(1, page), "per_page": max(1, min(100, per_page))}
