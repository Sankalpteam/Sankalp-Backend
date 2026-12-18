"""github_merge_pull_request - merge a pull request that is ready."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors

ALLOWED = {"merge", "squash", "rebase"}


async def run(
    user_id: str, repository: str, number: int, method: str = "merge", approved: bool = False
) -> dict[str, Any]:
    try:
        merged = await client.send(
            user_id,
            "PUT",
            f"/repos/{repository}/pulls/{int(number)}/merge",
            {"merge_method": method if method in ALLOWED else "merge"},
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = merged if isinstance(merged, dict) else {}
    done = bool(data.get("merged"))
    return {
        "ok": done,
        "repository": repository,
        "number": int(number),
        "merged": done,
        "sha": str(data.get("sha") or ""),
        "message": str(data.get("message") or ("Merged." if done else "GitHub did not merge this.")),
    }
