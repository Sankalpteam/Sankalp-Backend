"""github_list_pull_request_files - what a pull request changed."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, number: int, per_page: int = 30) -> dict[str, Any]:
    """Every file a pull request touched, not the first page of them.

    Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    answered about the typo rather than told to reconnect GitHub.

    A hundred are fetched per request and the loop runs until a short page arrives, so a large pull
    request is not reported as thirty files.
    """
    if int(number) < 1:
        raise ValueError("number must be a pull request number")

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
    while page <= 10:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/pulls/{int(number)}/files",
                per_page=100,
                page=page,
            )
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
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
    return {
        "ok": True,
        "repository": repository,
        "number": int(number),
        "files": files[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
