"""github_merge_pull_request - merge a pull request that is ready."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors
from . import prepare, present

ALLOWED = {"merge", "squash", "rebase"}


async def run(
    user_id: str, repository: str, number: int, method: str = "merge", approved: bool = False
) -> dict[str, Any]:
    # Shape first, then lookup. A lookup needs the account's token, so a caller with a typo must be
    # answered about the typo. And a bare name is resolved in the caller's own repositories - the only
    # list it may match - because writing to somebody else's repository is worse than any read.
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id,
        {"repository": repository, "number": number, "method": method, "approved": approved},
    )
    repository = prepared["repository"]
    number = prepared["number"]
    method = prepared["method"]

    try:
        merged = await client.send(
            user_id,
            "PUT",
            f"/repos/{repository}/pulls/{int(number)}/merge",
            {"merge_method": method if method in ALLOWED else "merge"},
        )
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
    data = merged if isinstance(merged, dict) else {}
    done = bool(data.get("merged"))
    result = {
        "ok": done,
        "repository": repository,
        "number": int(number),
        "merged": done,
        "sha": str(data.get("sha") or ""),
        "message": str(data.get("message") or ("Merged." if done else "GitHub did not merge this.")),
    }
    result["text"] = present.present(result)
    return result
