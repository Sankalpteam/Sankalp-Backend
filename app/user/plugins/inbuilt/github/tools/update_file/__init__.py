"""github_update_repository_file - write a file, or change an existing one."""

from __future__ import annotations

import base64
import re
from typing import Any

import httpx

from ... import client, errors, validation
from . import prepare, present

_SHA = re.compile(r"[0-9a-f]{40}")
_SECRET_NAMES = {"credentials", "credentials.json", "id_rsa", "id_ed25519", "secrets.json"}
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore")


def _refuse_secret_file(path: str) -> None:
    lower = path.casefold()
    name = lower.rsplit("/", 1)[-1]
    if (
        name.startswith(".env")
        or name in _SECRET_NAMES
        or name.endswith(_SECRET_SUFFIXES)
        or ".git/" in lower
    ):
        raise ValueError("refusing to commit a likely secret or private-key file")


async def run(
    user_id: str,
    repository: str,
    path: str,
    content: str,
    message: str = "",
    sha: str = "",
    branch: str = "",
    create: bool = False,
    approved: bool = False,
) -> dict[str, Any]:
    """Commit a text file, without overwriting content someone else changed.

    sha is required when the file exists, because GitHub has no other way to know the person was
    editing what they meant to edit. create says the file is new, and refuses a sha for the same
    reason. Passing neither is a new file only if GitHub answers 404 on the read - which this does,
    rather than guessing.

    Everything here raises ValueError or PermissionError; the route catches both and answers 400. A tool
    that returned an error dict instead would leave the route at 200 with an empty body.
    """
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id,
        {
            "repository": repository,
            "path": path,
            "content": content,
            "message": message,
            "sha": sha,
            "branch": branch,
            "create": create,
            "approved": approved,
        },
    )
    repository = prepared["repository"]
    target = prepared["path"]
    encoded = prepared["content"]
    # prepare() decides these; the names below were used without ever being bound.
    repo = repository
    normalized_sha = str(prepared.get("sha") or "")
    ref = str(prepared.get("branch") or "")

    payload: dict[str, Any] = {
        "message": (message or "").strip()[:200] or f"Update {target}",
        "content": base64.b64encode(encoded).decode("ascii"),
    }
    if not create:
        payload["sha"] = normalized_sha
    if ref:
        payload["branch"] = ref

    try:
        written = await client.send(user_id, "PUT", f"/repos/{repo}/contents/{target}", payload)
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
    data = written if isinstance(written, dict) else {}
    commit = data.get("commit") or {}
    result = {
        "ok": True,
        "repository": repo,
        "path": target,
        "created": create,
        "commit_sha": str(commit.get("sha") or ""),
        "html_url": str((data.get("content") or {}).get("html_url") or ""),
    }
    result["text"] = present.present(result)
    return result
