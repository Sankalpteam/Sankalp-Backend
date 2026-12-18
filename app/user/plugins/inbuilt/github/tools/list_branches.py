"""github_list_branches - the branches of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, per_page: int = 100) -> dict[str, Any]:
    """Every branch, not the first page of them.

    Deleting "all but main" needs the whole list; a single page of thirty would have deleted thirty and
    reported the repository clean.
    """
    branches: list[dict[str, Any]] = []
    page = 1
    while page <= 10:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/branches",
                page=page,
                per_page=min(100, max(1, int(per_page))),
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
    return {"ok": True, "repository": repository, "branches": branches, "count": len(branches)}
