"""github_update_repository_file - write a file, or change an existing one."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from .. import client, errors


async def run(
    user_id: str,
    repository: str,
    path: str,
    content: str,
    message: str,
    sha: str = "",
    branch: str = "",
) -> dict[str, Any]:
    """Write one file.

    GitHub refuses an update without the current file's sha, because it has no other way to know the
    person was editing what they meant to edit. When sha is not given it is read first, so a plain
    "change this file" works without the caller knowing about it.
    """
    target = (path or "").strip()
    if not target:
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "Which file should I write?"}

    current_sha = (sha or "").strip()
    if not current_sha:
        params: dict[str, Any] = {}
        if branch:
            params["ref"] = branch
        try:
            existing = await client.get(user_id, f"/repos/{repository}/contents/{target}", **params)
            if isinstance(existing, dict):
                current_sha = str(existing.get("sha") or "")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
            current_sha = ""

    body: dict[str, Any] = {
        "message": (message or "").strip() or f"Update {target}",
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
    }
    if current_sha:
        body["sha"] = current_sha
    if branch:
        body["branch"] = branch

    try:
        written = await client.send(user_id, "PUT", f"/repos/{repository}/contents/{target}", body)
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = written if isinstance(written, dict) else {}
    commit = data.get("commit") or {}
    return {
        "ok": True,
        "repository": repository,
        "path": target,
        "created": not current_sha,
        "commit_sha": str(commit.get("sha") or ""),
        "html_url": str((data.get("content") or {}).get("html_url") or ""),
    }
