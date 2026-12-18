"""github_get_commit - one commit, with the files it touched."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, sha: str) -> dict[str, Any]:
    ref = (sha or "").strip()
    if not ref:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "Which commit should I read?"}

    # Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    # answered about the typo rather than told to reconnect GitHub.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    try:
        payload = await client.get(user_id, f"/repos/{repository}/commits/{ref}")
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = payload if isinstance(payload, dict) else {}
    commit = data.get("commit") or {}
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
        "sha": str(data.get("sha") or ref),
        "message": str((commit.get("message") or "")).splitlines()[0][:200] if commit.get("message") else "",
        "author": str(((commit.get("author") or {}).get("name")) or ""),
        "date": str(((commit.get("author") or {}).get("date")) or ""),
        "files": files,
        "count": len(files),
    }
