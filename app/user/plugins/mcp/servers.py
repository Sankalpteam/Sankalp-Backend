"""The servers a person has added.

A server is a name, an https endpoint and an optional token. Nothing about its tools is stored: they
are asked for when the model needs them, which is the point of MCP over shipping a catalogue with
every message.

The token is encrypted with the same key the connector tokens use. A table of live credentials in
clear text is a table that leaks them.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.storage.database import connect

# A person does not run fifty servers, and a list endpoint that reads them all is the second half of
# the same problem.
MAX_SERVERS = 20

_MAX_NAME = 60
_MAX_URL = 500


def _fernet():
    from app.capabilities.connectors.integrations import _fernet as connector_fernet

    return connector_fernet()


def _clean(name: object, url: object) -> tuple[str, str]:
    label = str(name or "").strip()[:_MAX_NAME]
    if not label:
        raise ValueError("a server needs a name")

    raw = str(url or "").strip()[:_MAX_URL]
    if not raw:
        raise ValueError("a server needs a URL")

    # https only: over http the token travels in clear text, and the token is the whole reason the
    # field exists.
    if not raw.lower().startswith("https://"):
        raise ValueError("the server URL must start with https://")

    return label, raw


def create(user_id: str, name: object, url: object, token: object = "") -> dict[str, Any]:
    owner = str(user_id or "").strip()
    if not owner:
        raise ValueError("a server needs an owner")

    label, endpoint = _clean(name, url)
    secret = str(token or "").strip()

    with connect() as connection:
        held = connection.execute(
            "SELECT COUNT(*) FROM mcp_servers WHERE user_id=?", (owner,)
        ).fetchone()[0]

        if int(held) >= MAX_SERVERS:
            raise ValueError(f"this account already has {MAX_SERVERS} servers; remove one first")

        identifier = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO mcp_servers (id, user_id, name, url, token_encrypted, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (
                identifier,
                owner,
                label,
                endpoint,
                _fernet().encrypt(secret.encode("utf-8")) if secret else None,
                int(time.time()),
            ),
        )

    return {"id": identifier, "name": label, "url": endpoint, "hasToken": bool(secret)}


def list_for(user_id: str) -> list[dict[str, Any]]:
    owner = str(user_id or "").strip()
    if not owner:
        return []

    with connect() as connection:
        rows = connection.execute(
            "SELECT id, name, url, token_encrypted, enabled, created_at, last_seen_at, last_error, "
            "tools_json, tools_synced_at "
            "FROM mcp_servers WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
            (owner, MAX_SERVERS),
        ).fetchall()

    return [
        {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "url": str(row["url"]),
            "hasToken": row["token_encrypted"] is not None,
            "enabled": bool(row["enabled"]),
            "createdAt": int(row["created_at"]),
            "lastSeenAt": int(row["last_seen_at"]) if row["last_seen_at"] is not None else None,
            "lastError": str(row["last_error"] or ""),
            "tools": _read_tools(row["tools_json"]),
            "toolsSyncedAt": int(row["tools_synced_at"]) if row["tools_synced_at"] is not None else None,
        }
        for row in rows
    ]


def _read_tools(raw: object) -> list[dict[str, str]]:
    """The last tool list a server gave us, or [] if it has never answered."""
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [
        {"name": str(item.get("name") or ""), "description": str(item.get("description") or "")}
        for item in parsed
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]


def save_tools(user_id: str, server_id: str, tools: list[dict[str, str]]) -> None:
    """Cache what the server said, and when."""
    with connect() as connection:
        connection.execute(
            "UPDATE mcp_servers SET tools_json=?, tools_synced_at=?, last_error='' "
            "WHERE id=? AND user_id=?",
            (
                json.dumps(tools, separators=(",", ":")),
                int(time.time()),
                str(server_id or "").strip(),
                str(user_id or "").strip(),
            ),
        )


def record_error(user_id: str, server_id: str, message: str) -> None:
    """A server that stopped answering says so on its row, instead of the screen guessing."""
    with connect() as connection:
        connection.execute(
            "UPDATE mcp_servers SET last_error=? WHERE id=? AND user_id=?",
            (str(message or "")[:300], str(server_id or "").strip(), str(user_id or "").strip()),
        )


def remove(user_id: str, server_id: str) -> bool:
    owner = str(user_id or "").strip()
    identifier = str(server_id or "").strip()
    if not owner or not identifier:
        return False

    with connect() as connection:
        cursor = connection.execute(
            "DELETE FROM mcp_servers WHERE id=? AND user_id=?", (identifier, owner)
        )
        return cursor.rowcount > 0


def token_for(user_id: str, server_id: str) -> str:
    """The decrypted token, or ''. Never logged."""
    owner = str(user_id or "").strip()
    with connect() as connection:
        row = connection.execute(
            "SELECT token_encrypted FROM mcp_servers WHERE id=? AND user_id=?",
            (str(server_id or "").strip(), owner),
        ).fetchone()

    if row is None or row["token_encrypted"] is None:
        return ""

    try:
        return _fernet().decrypt(row["token_encrypted"]).decode("utf-8")
    except Exception:
        # A token that cannot be decrypted is a token that cannot be used; it is not an error worth
        # crashing a request over.
        return ""
