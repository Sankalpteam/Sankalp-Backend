"""What github_list_pull_request_files accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup. The number is checked before it goes into a URL path, and a number that is
    not a number is answered as a number rather than as a crash.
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

    return {
        "repository": repository,
        "number": number,
        "per_page": max(1, min(100, int(arguments.get("per_page") or 100))),
    }
