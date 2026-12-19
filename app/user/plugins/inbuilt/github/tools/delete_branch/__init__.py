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
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    targets: list[str] = []

    if keep:
        try:
            listing = await client.get(user_id, f"/repos/{repository}/branches", per_page=100)
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        targets = [
            str(item.get("name") or "")
            for item in (listing if isinstance(listing, list) else [])
            if isinstance(item, dict) and str(item.get("name") or "") not in {"", keep}
        ]
    elif branches:
        targets = [name for name in branches if str(name or "").strip()]
    elif branch.strip():
        targets = [branch.strip()]
    else:
        return {
            "ok": False,
            "code": "INVALID_ARGUMENT",
            "message": "Which branch should I delete? Give a branch, a list, or keep one and delete the rest.",
        }

    # An empty list is not a deletion. Before this, "all branches except main" arrived as a list with
    # one blank name, the list filtered to nothing, the loop ran zero times, and the answer said one
    # branch had been deleted - true about the call and false about the repository. A request that
    # resolves to no branch is answered as a request that named no branch.
    if not targets:
        return {
            "ok": False,
            "code": "INVALID_ARGUMENT",
            "message": "No branch was named, so nothing was deleted. Say which branch, or name the one to keep.",
        }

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
