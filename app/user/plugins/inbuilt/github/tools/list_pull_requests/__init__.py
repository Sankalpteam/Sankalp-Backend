"""github_list_pull_requests - the pull requests of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, repository: str, state: str = "open", page: int = 1, per_page: int = 20) -> dict[str, Any]:
    # What this tool accepts is decided in prepare.py, not here: the rule and the thing it guards are
    # edited independently, so one cannot break the other.
    prepared = await prepare.prepare(
        user_id,
        {"repository": repository, "state": state, "page": page, "per_page": per_page},
    )
    repository = prepared["repository"]
    state = prepared["state"]
    wanted = prepared["per_page"]
    start = prepared["page"]
    collected: list[dict[str, Any]] = []
    current = start
    while current <= start + 9:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/pulls",
                state=state if state in {"open", "closed", "all"} else "open",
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
    total = len(pulls)
    result = {
        "ok": True,
        "repository": repository,
        "pull_requests": pulls[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
    result["text"] = present.present(result)
    return result
