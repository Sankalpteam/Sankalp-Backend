"""What github_list_repository_commits accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup: a lookup needs the account's token, so a caller with a typo must be
    answered about the typo. A bare name is resolved in the caller's own repositories.

    A ref is checked before it goes into a URL path. `~` and `^` are allowed - they are how git spells
    "three commits back" - but two dots are not, because that is the compare separator.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    ref = str(arguments.get("ref") or "").strip()
    path = str(arguments.get("path") or "").strip()

    return {
        "repository": repository,
        "ref": validation.validated_repository_ref(ref) if ref else "",
        "path": validation.validated_repository_path(path) if path else "",
        "page": max(1, int(arguments.get("page") or 1)),
        "per_page": max(1, min(100, int(arguments.get("per_page") or 100))),
    }
