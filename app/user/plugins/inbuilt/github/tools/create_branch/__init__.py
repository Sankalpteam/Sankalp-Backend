"""github_create_branch - a new branch, from an existing one."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present


async def run(
    user_id: str, repository: str, branch: str, from_ref: str = "", approved: bool = False
) -> dict[str, Any]:
    """Create a branch pointing where from_ref points.

    from_ref defaults to the repository's default branch rather than the literal word "main": a
    repository whose default is master, or trunk, would have refused the guess.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id,
        {"repository": repository, "branch": branch, "from_ref": from_ref, "approved": approved},
    )
    repository = prepared["repository"]
    name = prepared["branch"]
    source = prepared["from_ref"]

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

    result = {
        "ok": True,
        "repository": repository,
        "branch": name,
        "from": source,
        "sha": sha,
        "ref": str((created or {}).get("ref") or f"refs/heads/{name}"),
    }
    result["text"] = present.present(result)
    return result
