"""github_create_pull_request - open a pull request from one branch into another."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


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
    # Shape first, then lookup. A lookup needs the account's token, so a caller with a typo must be
    # answered about the typo. And a bare name is resolved in the caller's own repositories - the only
    # list it may match - because writing to somebody else's repository is worse than any read.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    from_ref = (head or "").strip()
    if not from_ref:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "Which branch should this come from?"}

    into = (base or "").strip()
    if not into:
        try:
            repo = await client.get(user_id, f"/repos/{repository}")
            into = str((repo or {}).get("default_branch") or "main")
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    if from_ref == into:
        return {
            "ok": False,
            "code": "INVALID_ARGUMENT",
            "message": f"{from_ref} is already {into}. Give a different branch to merge from.",
        }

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
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = created if isinstance(created, dict) else {}
    return {
        "ok": True,
        "repository": repository,
        "number": int(data.get("number") or 0),
        "html_url": str(data.get("html_url") or ""),
        "head": from_ref,
        "base": into,
    }
