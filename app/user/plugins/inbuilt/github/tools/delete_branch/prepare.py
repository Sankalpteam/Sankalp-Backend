"""What github_delete_branch accepts."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The branches this call will delete, or ValueError naming what is wrong.

    It took one branch, so "delete all branches except main" deleted one and reported success. Many is
    the common case, so many is what it accepts.

    An empty list is not a deletion. A request that resolves to no branch is answered as a request that
    named no branch, because the loop running zero times and reporting success is true about the call
    and false about the repository.

    approved is checked last, and it is checked here rather than in the tool: deleting a branch cannot
    be undone, so nothing may reach the HTTP call without a person having confirmed it.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    keep = str(arguments.get("keep") or "").strip()
    branches = arguments.get("branches") or []
    single = str(arguments.get("branch") or "").strip()

    targets: list[str] = []
    if keep:
        # Every page, not the first. A repository with more than a hundred branches would have had the
        # rest left behind and the deletion reported as complete - the partial result this tool's own
        # answer is careful never to claim.
        names: list[str] = []
        page = 1
        while page <= 10:
            try:
                listing = await client.get(
                    user_id, f"/repos/{repository}/branches", page=page, per_page=100
                )
            except httpx.HTTPStatusError as exc:
                raise ValueError("I could not read that repository's branches") from exc
            if not isinstance(listing, list) or not listing:
                break
            names.extend(
                str(item.get("name") or "")
                for item in listing
                if isinstance(item, dict) and str(item.get("name") or "")
            )
            if len(listing) < 100:
                break
            page += 1
        targets = [name for name in names if name != keep]
    elif branches:
        targets = [str(name).strip() for name in branches if str(name or "").strip()]
    elif single:
        targets = [single]

    if not targets:
        raise ValueError(
            "No branch was named, so nothing was deleted. Say which branch, or name the one to keep."
        )

    # A repository's default branch is not a branch like the others: deleting it leaves the repository
    # without one, and GitHub answers with an error that says nothing about what the person meant. The
    # names are refused here so the answer can say why.
    protected = {"main", "master"}
    named = [name for name in targets if name.casefold() in protected]
    if named:
        raise ValueError(
            f"{', '.join(named)} is the repository's default branch and is not deleted. "
            "Name the branches you want removed, or keep the default one."
        )

    if not arguments.get("approved"):
        raise PermissionError(
            f"Deleting {len(targets)} branches cannot be undone. Confirm to continue."
        )
    return {"repository": repository, "targets": targets}
