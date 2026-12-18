"""github_list_repositories - every repository this account can see."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, page: int = 1, per_page: int = 100) -> dict[str, Any]:
    """One page of repositories, newest push first.

    A hundred per page because the list is read whole: a repository past the thirtieth was invisible to
    a lookup that asked for thirty, and the person was told they did not own their own repository.
    """
    try:
        items = await client.get(
            user_id,
            "/user/repos",
            page=max(1, int(page)),
            per_page=min(100, max(1, int(per_page))),
            # "updated", not "pushed": a repository pushed to last week but edited yesterday is the
            # one the person means when they ask for their repositories, and it is what GitHub's own
            # listing shows. "pushed" sorts by a narrower event and pushes recent edits down the list.
            sort="updated",
            direction="desc",
            affiliation="owner,collaborator,organization_member",
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    repositories = [
        {
            "full_name": str(item.get("full_name") or ""),
            "name": str(item.get("name") or ""),
            "private": bool(item.get("private")),
            "html_url": str(item.get("html_url") or ""),
            "default_branch": str(item.get("default_branch") or ""),
            "language": str(item.get("language") or ""),
            "stars": int(item.get("stargazers_count") or 0),
            "forks": int(item.get("forks_count") or 0),
            "open_issues": int(item.get("open_issues_count") or 0),
            "updated_at": str(item.get("updated_at") or ""),
        }
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
    ]
    return {"ok": True, "repositories": repositories, "count": len(repositories)}
