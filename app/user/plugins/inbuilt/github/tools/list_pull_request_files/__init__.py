"""github_list_pull_request_files - what a pull request changed."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, repository: str, number: int, per_page: int = 30) -> dict[str, Any]:
    """Every file a pull request touched, not the first page of them.

    Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    answered about the typo rather than told to reconnect GitHub.

    A hundred are fetched per request and the loop runs until a short page arrives, so a large pull
    request is not reported as thirty files.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "number": number, "per_page": per_page}
    )
    repository = prepared["repository"]
    number = prepared["number"]
    wanted = prepared["per_page"]
    collected: list[dict[str, Any]] = []
    page = 1
    while page <= 10:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/pulls/{int(number)}/files",
                per_page=100,
                page=page,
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
        page += 1

    files = [
        {
            "filename": str(item.get("filename") or ""),
            "status": str(item.get("status") or ""),
            "additions": int(item.get("additions") or 0),
            "deletions": int(item.get("deletions") or 0),
            "patch": str(item.get("patch") or "")[:4000],
        }
        for item in collected
    ]
    total = len(files)
    result = {
        "ok": True,
        "repository": repository,
        "number": int(number),
        "files": files[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
    result["text"] = present.present(result)
    return result
