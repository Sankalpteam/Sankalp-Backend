"""github_search_repository_code - find a string in a repository's files."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, query: str, per_page: int = 20) -> dict[str, Any]:
    """Find a string in a repository's files.

    Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    answered about the typo. A hundred are fetched per request and the loop runs until a short page
    arrives or the caller has what they asked for - GitHub stops paging a code search after a thousand
    results, so the loop is bounded at ten pages and says how many it actually saw.
    """
    term = (query or "").strip()
    if not term:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "What should I search for?"}

    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    wanted = max(1, int(per_page))
    collected: list[dict[str, Any]] = []
    page = 1
    total = 0
    while page <= 10:
        try:
            payload = await client.get(
                user_id,
                "/search/code",
                q=f"{term} repo:{repository}",
                per_page=100,
                page=page,
            )
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        if not isinstance(payload, dict):
            break
        total = int(payload.get("total_count") or 0)
        batch = [item for item in (payload.get("items") or []) if isinstance(item, dict)]
        collected.extend(batch)
        if len(batch) < 100 or len(collected) >= wanted or len(collected) >= total:
            break
        page += 1

    hits = [
        {
            "path": str(item.get("path") or ""),
            "html_url": str(item.get("html_url") or ""),
            "name": str(item.get("name") or ""),
        }
        for item in collected
    ]
    seen = len(hits)
    return {
        "ok": True,
        "repository": repository,
        "query": term,
        "matches": hits[:wanted],
        "count": total or seen,
        "shown": min(wanted, seen),
    }
