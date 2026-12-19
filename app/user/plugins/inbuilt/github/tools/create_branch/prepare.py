"""What github_create_branch accepts."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup. from_ref defaults to the repository's default branch rather than the
    literal word "main": a repository whose default is master, or trunk, would have refused the guess.

    approved is checked last, because a person who has not approved the write should still be told about
    a typo before being asked to confirm it.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    name = str(arguments.get("branch") or "").strip()
    if not name:
        raise ValueError("What should I call the new branch?")
    name = validation.validated_repository_ref(name)

    source = str(arguments.get("from_ref") or "").strip()
    if source:
        source = validation.validated_repository_ref(source)
    else:
        try:
            repo = await client.get(user_id, f"/repos/{repository}")
            source = str((repo or {}).get("default_branch") or "main")
        except httpx.HTTPStatusError as exc:
            raise ValueError("I could not read that repository's default branch") from exc

    if not arguments.get("approved"):
        raise PermissionError("Creating a branch writes to your repository. Confirm to continue.")
    return {"repository": repository, "branch": name, "from_ref": source}
