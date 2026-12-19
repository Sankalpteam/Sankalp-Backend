"""What github_search_repository_code accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup. An empty query is answered as an empty query: searching for nothing
    returns everything, which is the one answer nobody asked for.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    query = str(arguments.get("query") or "").strip()
    if not query:
        raise ValueError("What should I search for?")

    return {
        "repository": repository,
        "query": query,
        "per_page": max(1, min(100, int(arguments.get("per_page") or 100))),
    }
