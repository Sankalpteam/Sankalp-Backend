"""github_list_repository_commits - the history of one branch or path."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(
    user_id: str, repository: str, ref: str = "", path: str = "", page: int = 1, per_page: int = 100
) -> dict[str, Any]:
    """The commits a person asked for, from the repository they named.

    A hundred are fetched per request and the loop runs until a short page arrives, so "the last
    fifty commits" means fifty and not the first page of thirty. per_page is how many to show.

    A bare repository name is resolved in the caller's own repositories, as it is for branches.
    """
    # What this tool accepts is decided in prepare.py, not here: the rule and the thing it guards are
    # edited independently, so one cannot break the other.
    prepared = await prepare.prepare(
        user_id,
        {"repository": repository, "ref": ref, "path": path, "page": page, "per_page": per_page},
    )
    repository = prepared["repository"]
    ref = prepared["ref"]
    path = prepared["path"]
    wanted = prepared["per_page"]
    start = prepared["page"]
    collected: list[dict[str, Any]] = []
    current = start
    while current <= start + 9:
        params: dict[str, Any] = {"page": current, "per_page": 100}
        if ref:
            params["sha"] = ref
        if path:
            params["path"] = path
        try:
            items = await client.get(user_id, f"/repos/{repository}/commits", **params)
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
    # Newest first, as GitHub returns them and as the pages were appended. Nothing is re-sorted: a
    # second opinion about an order the provider already stated is how two callers come to disagree.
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
    total = len(commits)
    result = {
        "ok": True,
        "repository": repository,
        "commits": commits[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
    result["text"] = present.present(result)
    return result
