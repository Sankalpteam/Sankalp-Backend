"""github_compare_repository_commits - what changed between two refs."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(user_id: str, repository: str, base: str, head: str) -> dict[str, Any]:
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "base": base, "head": head}
    )
    repository = prepared["repository"]
    base = prepared["base"]
    head = prepared["head"]

    try:
        payload = await client.get(user_id, f"/repos/{repository}/compare/{base}...{head}")
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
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
    result = {
        "ok": True,
        "repository": repository,
        "base": base,
        "head": head,
        "ahead_by": int(data.get("ahead_by") or 0),
        "behind_by": int(data.get("behind_by") or 0),
        "files": files,
        "count": len(files),
    }
    result["text"] = present.present(result)
    return result
