"""What github_compare_repository_commits accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup. Both refs are checked before they go into a URL path, and two dots are
    refused: they are the compare separator, so a ref containing one would silently compare something
    other than what was asked for.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    base = validation.validated_repository_ref(str(arguments.get("base") or ""))
    head = validation.validated_repository_ref(str(arguments.get("head") or ""))
    if not base or not head:
        raise ValueError("Which two refs should I compare?")
    return {"repository": repository, "base": base, "head": head}
