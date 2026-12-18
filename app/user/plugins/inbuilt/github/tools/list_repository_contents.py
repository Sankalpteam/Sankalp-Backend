"""github_list_repository_contents - what is in a folder of the repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, path: str = "", ref: str = "") -> dict[str, Any]:
    params: dict[str, Any] = {}
    if ref:
        params["ref"] = ref
    try:
        payload = await client.get(user_id, f"/repos/{repository}/contents/{path}", **params)
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    items = payload if isinstance(payload, list) else [payload]
    entries = [
        {
            "name": str(item.get("name") or ""),
            "path": str(item.get("path") or ""),
            "type": str(item.get("type") or ""),
            "size": int(item.get("size") or 0),
            "sha": str(item.get("sha") or ""),
        }
        for item in items
        if isinstance(item, dict)
    ]
    return {"ok": True, "repository": repository, "path": path, "entries": entries, "count": len(entries)}
