"""github_update_repository_file - write a file, or change an existing one."""

from __future__ import annotations

import base64
import re
from typing import Any

import httpx

from .. import client, errors, validation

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
    # Shape first, then lookup. A lookup needs the account's token, so a caller with a typo must be
    # answered about the typo. And a bare name is resolved in the caller's own repositories - the only
    # list it may match - because writing to somebody else's repository is worse than any read.
    value = (repository or "").strip()
    if "/" in value:
        repository = validation.validated_repository(value)
    elif validation.is_plausible_repository_name(value):
        repository = await client.resolve_repository(user_id, value)
    else:
        raise ValueError("repository must use owner/name format")

    if not (user_id or "").strip():
        raise ValueError("user_id is required")
    repo = validation.validated_repository(repository)
    target = validation.validated_repository_path(path)
    if not target:
        raise ValueError("path must identify a file")
    if not approved:
        raise PermissionError("a valid, server-issued file-update approval is required")

    normalized_sha = (sha or "").strip().lower()
    if create:
        if normalized_sha:
            raise ValueError("new files must not specify an existing file SHA")
    elif not _SHA.fullmatch(normalized_sha):
        raise ValueError("updating an existing file requires its current 40-character Git object SHA")

    ref = validation.validated_repository_ref(branch)
    if not isinstance(content, str) or not content:
        raise ValueError("file content cannot be empty")
    encoded = content.encode("utf-8")
    if len(encoded) > validation.MAX_REPOSITORY_FILE_BYTES:
        raise ValueError(
            f"file content exceeds the {validation.MAX_REPOSITORY_FILE_BYTES}-byte limit"
        )
    if content != validation.redact_repository_secrets(content):
        raise ValueError(
            "file content appears to contain a credential or private key; remove it before committing"
        )
    _refuse_secret_file(target)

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
        return {"ok": False, "code": "GITHUB_FAILED", "message": errors.explain(exc)}

    data = written if isinstance(written, dict) else {}
    commit = data.get("commit") or {}
    return {
        "ok": True,
        "repository": repo,
        "path": target,
        "created": create,
        "commit_sha": str(commit.get("sha") or ""),
        "html_url": str((data.get("content") or {}).get("html_url") or ""),
    }
