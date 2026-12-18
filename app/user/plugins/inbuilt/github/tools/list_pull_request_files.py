"""github_list_pull_request_files - what a pull request changed."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, number: int, per_page: int = 30) -> dict[str, Any]:
    try:
        items = await client.get(
            user_id,
            f"/repos/{repository}/pulls/{int(number)}/files",
            per_page=min(100, max(1, int(per_page))),
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    files = [
        {
            "filename": str(item.get("filename") or ""),
            "status": str(item.get("status") or ""),
            "additions": int(item.get("additions") or 0),
            "deletions": int(item.get("deletions") or 0),
            "patch": str(item.get("patch") or "")[:4000],
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "repository": repository, "number": int(number), "files": files, "count": len(files)}
