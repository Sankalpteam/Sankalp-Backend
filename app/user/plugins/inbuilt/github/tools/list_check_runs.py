"""github_list_check_runs - the CI result for one ref."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors, validation

_FAILED = {"failure", "timed_out", "cancelled"}


async def run(user_id: str, repository: str, ref: str, per_page: int = 30) -> dict[str, Any]:
    """Every check run on a ref, not the first page of them.

    Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    answered about the typo rather than told to reconnect GitHub.

    The ref is checked before it is pasted into a URL path. A hundred runs are fetched per request and
    the loop runs until a short page arrives, so \"did CI pass\" is answered from the whole set.
    """
    wanted_ref = validation.validated_repository_ref(ref)
    if not wanted_ref:
        return {
            "ok": False,
            "code": "INVALID_ARGUMENT",
            "message": "Which branch or commit should I check?",
        }

    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    wanted = max(1, int(per_page))
    collected: list[dict[str, Any]] = []
    page = 1
    while page <= 10:
        try:
            payload = await client.get(
                user_id,
                f"/repos/{repository}/commits/{wanted_ref}/check-runs",
                per_page=100,
                page=page,
            )
        except httpx.HTTPStatusError as exc:
            return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        if not isinstance(payload, dict):
            break
        batch = [item for item in (payload.get("check_runs") or []) if isinstance(item, dict)]
        collected.extend(batch)
        if len(batch) < 100 or len(collected) >= wanted:
            break
        page += 1

    runs = [
        {
            "name": str(item.get("name") or ""),
            "status": str(item.get("status") or ""),
            "conclusion": str(item.get("conclusion") or ""),
            "html_url": str(item.get("html_url") or ""),
        }
        for item in collected
    ]
    failed = [run for run in runs if run["conclusion"] in _FAILED]
    total = len(runs)
    return {
        "ok": True,
        "repository": repository,
        "ref": wanted_ref,
        "check_runs": runs[:wanted],
        "count": total,
        "shown": min(wanted, total),
        "failed": failed,
    }
