"""github_search_repository_code - find a string in a repository's files."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, query: str, per_page: int = 20) -> dict[str, Any]:
    term = (query or "").strip()
    if not term:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "What should I search for?"}
    try:
        payload = await client.get(
            user_id,
            "/search/code",
            q=f"{term} repo:{repository}",
            per_page=min(100, max(1, int(per_page))),
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    hits = [
        {
            "path": str(item.get("path") or ""),
            "html_url": str(item.get("html_url") or ""),
            "name": str(item.get("name") or ""),
        }
        for item in ((payload or {}).get("items") or [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "repository": repository, "query": term, "matches": hits, "count": len(hits)}
