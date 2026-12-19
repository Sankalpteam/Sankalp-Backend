"""github_read_repository_file - one file's contents, at one ref."""

from __future__ import annotations

import base64
import binascii
from typing import Any

import httpx

from ... import client, errors
from . import prepare, present

MAX_BYTES = 400_000


async def run(user_id: str, repository: str, path: str, ref: str = "") -> dict[str, Any]:
    # What this tool accepts is decided in prepare.py, not here.
    prepared = await prepare.prepare(
        user_id, {"repository": repository, "path": path, "ref": ref}
    )
    repository = prepared["repository"]
    path = prepared["path"]
    ref = prepared["ref"]

    params: dict[str, Any] = {}
    if ref:
        params["ref"] = ref
    try:
        payload = await client.get(user_id, f"/repos/{repository}/contents/{path}", **params)
    except httpx.HTTPStatusError as exc:
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}
        _failed["text"] = present.present(_failed)
        return _failed
    if not isinstance(payload, dict):
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": "That path is not a file."}
        _failed["text"] = present.present(_failed)
        return _failed
    encoded = str(payload.get("content") or "")
    try:
        raw = base64.b64decode(encoded) if encoded else b""
    except (binascii.Error, ValueError):
        _failed = {"ok": False, "code": "GITHUB_FAILED", "message": "That file is not readable text."}
        _failed["text"] = present.present(_failed)
        return _failed
    if len(raw) > MAX_BYTES:
        return {
            "ok": False,
            "code": "FILE_TOO_LARGE",
            "message": f"That file is {len(raw)} bytes. Ask for a smaller one, or a specific range.",
        }

    result = {
        "ok": True,
        "repository": repository,
        "path": str(payload.get("path") or path),
        "sha": str(payload.get("sha") or ""),
        "size": int(payload.get("size") or len(raw)),
        "text": raw.decode("utf-8", errors="replace"),
    }
    result["text"] = present.present(result)
    return result
