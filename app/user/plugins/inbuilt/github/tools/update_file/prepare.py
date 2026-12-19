"""What github_update_file accepts."""

from __future__ import annotations

import re
from typing import Any

from ... import client, validation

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


async def prepare(user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """What may be committed, or ValueError naming what is wrong.

    sha is required when the file exists, because GitHub has no other way to know the person was editing
    what they meant to edit. create says the file is new, and refuses a sha for the same reason.

    approved is checked before the content is looked at, and the content itself is checked for a
    credential: committing a key to a public repository cannot be taken back.
    """
    raw = str(arguments.get("repository") or "").strip()
    if "/" in raw:
        repository = validation.validated_repository(raw)
    elif validation.is_plausible_repository_name(raw):
        repository = await client.resolve_repository(user_id, raw)
    else:
        raise ValueError("repository must use owner/name format")

    target = validation.validated_repository_path(str(arguments.get("path") or ""))
    if not target:
        raise ValueError("path must identify a file")

    if not arguments.get("approved"):
        raise PermissionError("a valid, server-issued file-update approval is required")

    create = bool(arguments.get("create"))
    normalized_sha = str(arguments.get("sha") or "").strip().lower()
    if create:
        if normalized_sha:
            raise ValueError("new files must not specify an existing file SHA")
    elif not _SHA.fullmatch(normalized_sha):
        raise ValueError("updating an existing file requires its current 40-character Git object SHA")

    content = arguments.get("content")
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

    return {
        "repository": repository,
        "path": target,
        "content": encoded,
        "message": str(arguments.get("message") or "").strip()[:200],
        "sha": normalized_sha,
        "branch": validation.validated_repository_ref(str(arguments.get("branch") or "")),
        "create": create,
    }
