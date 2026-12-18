"""github_list_pull_requests - the pull requests of one repository."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation


async def run(user_id: str, repository: str, state: str = "open", page: int = 1, per_page: int = 20) -> dict[str, Any]:
    # The name is checked before the token is read. A caller with a malformed repository should be told
    # about the repository - "use owner/name" - not about a connection that may be perfectly fine. The
    # order used to be the other way round here, and the person was sent to reconnect for a typo.
    # Raised, not returned: the route catches ValueError and answers 400 with the sentence. A tool that
    # returned an error dict instead would leave the route at 200 with an empty body, which is what the
    # test caught.
    # Shape first, then lookup. A name that could not be a repository at all is answered as a name -
    # "use owner/name" - before any request, because a lookup needs the account's token and a caller
    # with a typo should not be told to reconnect. Only a name that could be one is looked up.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    wanted = max(1, int(per_page))
    start = max(1, int(page))
    collected: list[dict[str, Any]] = []
    current = start
    while current <= start + 9:
        try:
            items = await client.get(
                user_id,
                f"/repos/{repository}/pulls",
                state=state if state in {"open", "closed", "all"} else "open",
                page=current,
                per_page=100,
            )
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        if not isinstance(items, list) or not items:
            break
        collected.extend(item for item in items if isinstance(item, dict))
        if len(items) < 100 or len(collected) >= wanted:
            break
        current += 1

    items = collected
    pulls = [
        {
            "number": int(item.get("number") or 0),
            "title": str(item.get("title") or ""),
            "state": str(item.get("state") or ""),
            "draft": bool(item.get("draft")),
            "author": str((item.get("user") or {}).get("login") or ""),
            "head": str((item.get("head") or {}).get("ref") or ""),
            "base": str((item.get("base") or {}).get("ref") or ""),
            "html_url": str(item.get("html_url") or ""),
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    total = len(pulls)
    return {
        "ok": True,
        "repository": repository,
        "pull_requests": pulls[:wanted],
        "count": total,
        "shown": min(wanted, total),
    }
