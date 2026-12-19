"""What github_get_commit accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup: a lookup needs the account's token, so a caller with a typo must be
    answered about the typo. The ref is checked before it goes into a URL path.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    ref = validation.validated_repository_ref(str(arguments.get("sha") or arguments.get("ref") or ""))
    if not ref:
        raise ValueError("Which commit should I read?")
    return {"repository": repository, "ref": ref}
