"""github_list_repository_contents - what is in a folder of the repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, path: str = "", ref: str = "") -> dict[str, Any]:
    # Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    # answered about the typo rather than told to reconnect GitHub.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    path = validation.validated_repository_path(path)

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
