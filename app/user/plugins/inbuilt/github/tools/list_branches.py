"""github_list_branches - the branches of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors
from .rules import list_branches as rules


async def run(user_id: str, repository: str, per_page: int = 100) -> dict[str, Any]:
    """Every branch, not the first page of them.

    Deleting "all but main" needs the whole list, and so does "how many branches are there" - a page of
    thirty would answer both wrongly and sound certain doing it.

    per_page is what the caller asked to see, not what to fetch: a hundred are fetched per request and
    the loop continues until a short page arrives, so the count is the repository's, not the limit's.
    """
    # A name without an owner is what a person says; the owner is the account they are already in.
    # Resolved against their own repositories, so a bare name can never reach somebody else's.
    repository = await client.resolve_repository(user_id, repository)

    wanted = max(1, int(per_page))
    branches: list[dict[str, Any]] = []
    page = 1
    while page <= 10:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/branches",
                page=page,
                per_page=100,
            )
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        if not isinstance(items, list) or not items:
            break
        branches.extend(
            {
                "name": str(item.get("name") or ""),
                "sha": str((item.get("commit") or {}).get("sha") or ""),
                "protected": bool(item.get("protected")),
            }
            for item in items
            if isinstance(item, dict)
        )
        if len(items) < 100:
            break
        page += 1

    total = len(branches)
    return {
        "ok": True,
        "repository": repository,
        "branches": branches[:wanted],
        "count": total,
        "total": total,
        "shown": min(wanted, total),
    }
