"""github_list_pull_requests - the pull requests of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, state: str = "open", page: int = 1, per_page: int = 20) -> dict[str, Any]:
    try:
        items = await client.get(
            user_id,
            f"/repos/{repository}/pulls",
            state=state if state in {"open", "closed", "all"} else "open",
            page=max(1, int(page)),
            per_page=min(100, max(1, int(per_page))),
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    pulls = [
        {
            "number": int(item.get("number") or 0),
            "title": str(item.get("title") or ""),
            "state": str(item.get("state") or ""),
            "draft": bool(item.get("draft")),
            "author": str((item.get("user") or {}).get("login") or ""),
            "head": str((item.get("head") or {}).get("ref") or ""),
            "base": str((item.get("base") or {}).get("ref") or ""),
            "html_url": str(item.get("html_url") or ""),
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "repository": repository, "pull_requests": pulls, "count": len(pulls)}
