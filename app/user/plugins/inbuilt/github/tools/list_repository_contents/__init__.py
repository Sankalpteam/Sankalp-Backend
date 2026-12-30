"""github_list_repository_contents - what is in a folder of the repository."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, repository: str, path: str = "", ref: str = "") -> dict[str, Any]:
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "path": path, "ref": ref}
    )
    repository = prepared["repository"]
    path = prepared["path"]
    ref = prepared["ref"]

    try:
        payload = await client.get(
            user_id,
            f"/repos/{repository}/contents/{path}",
            **({"ref": ref} if ref else {}),
        )
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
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
    result = {"ok": True, "repository": repository, "path": path, "entries": entries, "count": len(entries)}
    result["text"] = present.present(result)
    return result
