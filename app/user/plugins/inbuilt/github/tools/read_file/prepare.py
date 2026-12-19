"""What github_read_repository_file accepts."""

from __future__ import annotations

from typing import Any

from ... import client, validation


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments this tool may run with, or ValueError naming what is wrong.

    Shape first, then lookup: a lookup needs the account's token, so a caller with a typo must be
    answered about the typo. The path is checked too, so a parent segment cannot walk out of the
    repository.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    path = validation.validated_repository_path(str(arguments.get("path") or ""))
    if not path:
        raise ValueError("path must identify a file")

    ref = str(arguments.get("ref") or "").strip()
    return {
        "repository": repository,
        "path": path,
        "ref": validation.validated_repository_ref(ref) if ref else "",
    }
