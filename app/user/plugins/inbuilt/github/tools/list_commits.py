"""github_list_repository_commits - the history of one branch or path."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(
    user_id: str, repository: str, ref: str = "", path: str = "", page: int = 1, per_page: int = 30
) -> dict[str, Any]:
    params: dict[str, Any] = {"page": max(1, int(page)), "per_page": min(100, max(1, int(per_page)))}
    if ref:
        params["sha"] = ref
    if path:
        params["path"] = path
    try:
        items = await client.get(user_id, f"/repos/{repository}/commits", **params)
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    commits = [
        {
            "sha": str(item.get("sha") or ""),
            "message": str(((item.get("commit") or {}).get("message") or "")).splitlines()[0][:200],
            "author": str((((item.get("commit") or {}).get("author") or {}).get("name")) or ""),
            "date": str((((item.get("commit") or {}).get("author") or {}).get("date")) or ""),
            "html_url": str(item.get("html_url") or ""),
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "repository": repository, "commits": commits, "count": len(commits)}
