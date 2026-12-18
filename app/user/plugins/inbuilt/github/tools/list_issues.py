"""github_list_assigned_issues - the issues assigned to this account."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, page: int = 1, per_page: int = 20) -> dict[str, Any]:
    try:
        items = await client.get(
            user_id,
            "/issues",
            filter="assigned",
            state="open",
            page=max(1, int(page)),
            per_page=min(100, max(1, int(per_page))),
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    issues = [
        {
            "number": int(item.get("number") or 0),
            "title": str(item.get("title") or ""),
            "repository": str((item.get("repository") or {}).get("full_name") or ""),
            "html_url": str(item.get("html_url") or ""),
            "is_pull_request": "pull_request" in item,
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "issues": issues, "count": len(issues)}
