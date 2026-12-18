"""github_list_check_runs - the CI result for one ref."""

from __future__ import annotations

from typing import Any

import httpx

from .. import client, errors


async def run(user_id: str, repository: str, ref: str, per_page: int = 30) -> dict[str, Any]:
    if not ref:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "Which branch or commit should I check?"}
    try:
        payload = await client.get(
            user_id,
            f"/repos/{repository}/commits/{ref}/check-runs",
            per_page=min(100, max(1, int(per_page))),
        )
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    runs = [
        {
            "name": str(item.get("name") or ""),
            "status": str(item.get("status") or ""),
            "conclusion": str(item.get("conclusion") or ""),
            "html_url": str(item.get("html_url") or ""),
        }
        for item in (((payload or {}).get("check_runs")) or [])
        if isinstance(item, dict)
    ]
    failed = [run for run in runs if run["conclusion"] in {"failure", "timed_out", "cancelled"}]
    return {
        "ok": True,
        "repository": repository,
        "ref": ref,
        "check_runs": runs,
        "count": len(runs),
        "failed": failed,
    }
