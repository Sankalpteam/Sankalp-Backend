"""What github_merge_pull_request accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation

ALLOWED = {"merge", "squash", "rebase"}


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup. The number is checked before it goes into a URL path, and a method that is
    not one GitHub knows is answered as the default rather than sent and rejected.

    approved is checked last, and it is the one that matters most here: merging cannot be undone, and
    this tool never read the argument before.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    try:
        number = int(arguments.get("number") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("number must be a pull request number") from exc
    if number < 1:
        raise ValueError("number must be a pull request number")

    method = str(arguments.get("method") or "merge").strip().lower()
    if method not in ALLOWED:
        method = "merge"

    if not arguments.get("approved"):
        raise PermissionError("Merging a pull request cannot be undone. Confirm to continue.")
    return {"repository": repository, "number": number, "method": method}
