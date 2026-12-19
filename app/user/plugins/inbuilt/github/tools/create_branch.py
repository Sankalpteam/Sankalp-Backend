"""github_create_branch - a new branch, from an existing one."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(
    user_id: str, repository: str, branch: str, from_ref: str = "", approved: bool = False
) -> dict[str, Any]:
    """Create a branch pointing where from_ref points.

    from_ref defaults to the repository's default branch rather than the literal word "main": a
    repository whose default is master, or trunk, would have refused the guess.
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

    name = (branch or "").strip()
    if not name:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "What should I call the new branch?"}

    source = (from_ref or "").strip()
    if not source:
        try:
            repo = await client.get(user_id, f"/repos/{repository}")
            source = str((repo or {}).get("default_branch") or "main")
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    try:
        base = await client.get(user_id, f"/repos/{repository}/git/ref/heads/{source}")
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    sha = str(((base or {}).get("object") or {}).get("sha") or "")
    if not sha:
        return {"ok": False, "code": "GITHUB_FAILED", "message": f"I could not find {source} to branch from."}

    try:
        created = await client.send(
            user_id, "POST", f"/repos/{repository}/git/refs", {"ref": f"refs/heads/{name}", "sha": sha}
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    return {
        "ok": True,
        "repository": repository,
        "branch": name,
        "from": source,
        "sha": sha,
        "ref": str((created or {}).get("ref") or f"refs/heads/{name}"),
    }
