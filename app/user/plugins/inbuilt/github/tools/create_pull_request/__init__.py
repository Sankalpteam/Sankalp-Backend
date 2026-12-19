"""github_create_pull_request - open a pull request from one branch into another."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(
    user_id: str,
    repository: str,
    title: str,
    head: str,
    base: str = "",
    body: str = "",
    approved: bool = False,
) -> dict[str, Any]:
    """Open a pull request.

    base defaults to the repository's own default branch rather than the word "main", so a repository
    whose default is master or trunk does not refuse the guess.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id,
        {
            "repository": repository,
            "title": title,
            "head": head,
            "base": base,
            "body": body,
            "approved": approved,
        },
    )
    repository = prepared["repository"]
    from_ref = prepared["head"]
    into = prepared["base"]
    title = prepared["title"]

    try:
        created = await client.send(
            user_id,
            "POST",
            f"/repos/{repository}/pulls",
            {
                "title": (title or "").strip() or f"Merge {from_ref} into {into}",
                "head": from_ref,
                "base": into,
                "body": body or "",
            },
        )
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
    data = created if isinstance(created, dict) else {}
    result = {
        "ok": True,
        "repository": repository,
        "number": int(data.get("number") or 0),
        "html_url": str(data.get("html_url") or ""),
        "url": str(data.get("html_url") or ""),
        "title": str(data.get("title") or title),
        "head": from_ref,
        "base": into,
    }
    result["text"] = present.present(result)
    return result
