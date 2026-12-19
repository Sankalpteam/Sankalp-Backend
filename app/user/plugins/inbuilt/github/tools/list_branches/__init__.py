"""github_list_branches - the branches of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, repository: str, per_page: int = 100) -> dict[str, Any]:
    """Every branch, not the first page of them.

    Deleting "all but main" needs the whole list, and so does "how many branches are there" - a page of
    thirty would answer both wrongly and sound certain doing it.

    per_page is what the caller asked to see, not what to fetch: a hundred are fetched per request and
    the loop continues until a short page arrives, so the count is the repository's, not the limit's.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "per_page": per_page}
    )
    repository = prepared["repository"]
    wanted = prepared["per_page"]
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
            _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
            _failed["text"] = present.present(_failed)
            return _failed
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
    result = {
        "ok": True,
        "repository": repository,
        "branches": branches[:wanted],
        "count": total,
        "total": total,
        "shown": min(wanted, total),
    }
    result["text"] = present.present(result)
    return result
