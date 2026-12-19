"""What github_create_pull_request accepts."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    base defaults to the repository's own default branch rather than the word "main", so a repository
    whose default is master or trunk does not refuse the guess. A head equal to the base is answered as
    such: GitHub would reject it, and the person deserves to know why before the request is sent.

    approved is checked last, so a typo is answered before the person is asked to confirm a write.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    head = str(arguments.get("head") or "").strip()
    if not head:
        raise ValueError("Which branch should this come from?")
    head = validation.validated_repository_ref(head)

    base = str(arguments.get("base") or "").strip()
    if base:
        base = validation.validated_repository_ref(base)
    else:
        try:
            repo = await client.get(user_id, f"/repos/{repository}")
            base = str((repo or {}).get("default_branch") or "main")
        except httpx.HTTPStatusError as exc:
            raise ValueError("I could not read that repository's default branch") from exc

    if head == base:
        raise ValueError(f"{head} is already {base}. Give a different branch to merge from.")

    if not arguments.get("approved"):
        raise PermissionError("Opening a pull request writes to your repository. Confirm to continue.")

    title = str(arguments.get("title") or "").strip() or f"Merge {head} into {base}"
    return {
        "repository": repository,
        "title": title,
        "head": head,
        "base": base,
        "body": str(arguments.get("body") or ""),
    }
