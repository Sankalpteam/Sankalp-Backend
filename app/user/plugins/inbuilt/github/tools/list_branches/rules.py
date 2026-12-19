"""What github_list_branches accepts."""

from __future__ import annotations

from typing import Any

from .... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup: a lookup needs the account's token, so a caller with a typo must be
    answered about the typo. A bare name is resolved in the caller's own repositories, which is the
    only list it may match.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    per_page = int(arguments.get("per_page") or 100)
    return {"repository": repository, "per_page": max(1, min(100, per_page))}
