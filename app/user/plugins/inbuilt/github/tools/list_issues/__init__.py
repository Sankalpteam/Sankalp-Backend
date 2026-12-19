"""github_list_assigned_issues - the issues assigned to this account."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, page: int = 1, per_page: int = 20) -> dict[str, Any]:
    """The issues assigned to this account, from every repository it can see.

    There is no repository argument because there is no repository: GitHub answers this one for the
    account, and the repository is a field on each result.

    A hundred are fetched per request and the loop runs until a short page arrives, so "how many
    issues do I have" is the account's count and not the first page of twenty.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = prepare.prepare(user_id, {"page": page, "per_page": per_page})
    wanted = prepared["per_page"]
    start = prepared["page"]
    collected: list[dict[str, Any]] = []
    current = start
    while current <= start + 9:
        try:
            items = await client.get(
                user_id,
                "/issues",
                filter="assigned",
                state="open",
                page=current,
                per_page=100,
            )
        except httpx.HTTPStatusError as exc:
            _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
            _failed["text"] = present.present(_failed)
            return _failed
        if not isinstance(items, list) or not items:
            break
        collected.extend(item for item in items if isinstance(item, dict))
        if len(items) < 100 or len(collected) >= wanted:
            break
        current += 1

    items = collected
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
    total = len(issues)
    result = {
        "ok": True,
        "issues": issues[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
    result["text"] = present.present(result)
    return result
