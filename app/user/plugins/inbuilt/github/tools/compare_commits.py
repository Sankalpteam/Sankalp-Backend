"""github_compare_repository_commits - what changed between two refs."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, base: str, head: str) -> dict[str, Any]:
    if not base or not head:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "Which two refs should I compare?"}

    # Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    # answered about the typo rather than told to reconnect GitHub.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    # A ref is pasted into a URL path. Two dots are the compare separator, so a ref containing one
    # would silently become a different comparison.
    base = validation.validated_repository_ref(base)
    head = validation.validated_repository_ref(head)

    try:
        payload = await client.get(user_id, f"/repos/{repository}/compare/{base}...{head}")
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = payload if isinstance(payload, dict) else {}
    files = [
        {
            "filename": str(item.get("filename") or ""),
            "status": str(item.get("status") or ""),
            "additions": int(item.get("additions") or 0),
            "deletions": int(item.get("deletions") or 0),
        }
        for item in (data.get("files") or [])
        if isinstance(item, dict)
    ]
    return {
        "ok": True,
        "repository": repository,
        "base": base,
        "head": head,
        "ahead_by": int(data.get("ahead_by") or 0),
        "behind_by": int(data.get("behind_by") or 0),
        "files": files,
        "count": len(files),
    }
