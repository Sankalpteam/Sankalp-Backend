"""github_list_check_runs - the CI result for one ref."""

from __future__ import annotations

from typing import Any

import httpx

from ... import client, errors, validation
from . import prepare, present

_FAILED = {"failure", "timed_out", "cancelled"}


async def run(user_id: str, repository: str, ref: str, per_page: int = 30) -> dict[str, Any]:
    """Every check run on a ref, not the first page of them.

    Shape first, then lookup: a lookup needs the account's token, and a caller with a typo should be
    answered about the typo rather than told to reconnect GitHub.

    The ref is checked before it is pasted into a URL path. A hundred runs are fetched per request and
    the loop runs until a short page arrives, so \"did CI pass\" is answered from the whole set.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "ref": ref, "per_page": per_page}
    )
    repository = prepared["repository"]
    wanted_ref = prepared["ref"]
    wanted = prepared["per_page"]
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
            _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
            _failed["text"] = present.present(_failed)
            return _failed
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
    result = {
        "ok": True,
        "repository": repository,
        "ref": wanted_ref,
        "check_runs": runs[:wanted],
        "count": total,
        "shown": min(wanted, total),
        "failed": failed,
    }
    result["text"] = present.present(result)
    return result
