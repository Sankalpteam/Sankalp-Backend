"""github_read_repository_file - one file's contents, at one ref."""

from __future__ import annotations

import base64
import binascii
from typing import Any

import httpx

from .. import client, errors, validation

MAX_BYTES = 400_000


async def run(user_id: str, repository: str, path: str, ref: str = "") -> dict[str, Any]:
    # Shape first, then lookup, for the same reason as the listing tools: a lookup needs the account's
    # token, and a caller who mistyped a name should not be told to reconnect GitHub.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    path = validation.validated_repository_path(path)
    if not path:
        raise ValueError("path must identify a file")

    params: dict[str, Any] = {}
    if ref:
        params["ref"] = ref
    try:
        payload = await client.get(user_id, f"/repos/{repository}/contents/{path}", **params)
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    if not isinstance(payload, dict):
        return {"ok": False, "code": "GITHUB_FAILED", "message": "That path is not a file."}

    encoded = str(payload.get("content") or "")
    try:
        raw = base64.b64decode(encoded) if encoded else b""
    except (binascii.Error, ValueError):
        return {"ok": False, "code": "GITHUB_FAILED", "message": "That file is not readable text."}

    if len(raw) > MAX_BYTES:
        return {
            "ok": False,
            "code": "FILE_TOO_LARGE",
            "message": f"That file is {len(raw)} bytes. Ask for a smaller one, or a specific range.",
        }

    return {
        "ok": True,
        "repository": repository,
        "path": str(payload.get("path") or path),
        "sha": str(payload.get("sha") or ""),
        "size": int(payload.get("size") or len(raw)),
        "text": raw.decode("utf-8", errors="replace"),
    }
