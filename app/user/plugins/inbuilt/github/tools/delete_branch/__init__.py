"""github_delete_branch - one branch, or every branch but one."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present
from ...models import BranchDeletion


async def run(
    user_id: str,
    repository: str,
    branch: str = "",
    branches: list[str] | None = None,
    keep: str = "",
    approved: bool = False,
) -> dict[str, Any]:
    """Delete a branch, a list of them, or every branch except one.

    It took one branch, so "delete all branches except main" deleted one and reported success: the
    model called it once, and the answer was true about the branch it was given and false about the
    account. Many is the common case, so many is what it accepts.

    One failure does not stop the rest, and the answer says which were deleted and which were not. A
    partial deletion reported as complete is worse than a refusal.
    """
    # Shape first, then lookup. A lookup needs the account's token, so a caller with a typo must be
    # answered about the typo. And a bare name is resolved in the caller's own repositories - the only
    # list it may match - because writing to somebody else's repository is worse than any read.
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id,
        {
            "repository": repository,
            "branch": branch,
            "branches": branches,
            "keep": keep,
            "approved": approved,
        },
    )
    repository = prepared["repository"]
    targets = prepared["targets"]

    record = BranchDeletion(requested=len(targets))

    async with client.client() as http:
        for name in targets:
            try:
                response = await http.delete(
                    f"{client.BASE_URL}/repos/{repository}/git/refs/heads/{name}",
                    headers=client.headers(client.token_for(user_id)),
                )
                response.raise_for_status()
                record.deleted.append(name)
            except httpx.HTTPStatusError as exc:
                # explain() already knows a 422 on the default branch and says so in words.
                record.failed.append({"branch": name, "error": errors.explain(exc)})
            except httpx.HTTPError as exc:
                record.failed.append({"branch": name, "error": str(exc)[:200]})

    result = record.as_dict()
    result.update({"ok": not record.failed, "repository": repository})
    result["text"] = present.present(result)
    return result
