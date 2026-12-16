"""API keys.

The developer console has called GET /v1/keys, POST /v1/keys and POST /v1/keys/revoke since it was
written. None of them existed, so the screen that manages every developer's credentials answered 404
on all three.

Only a hash is stored. The key is shown once, at creation, and never again - a table of live
credentials is a table that leaks them.
"""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from typing import Any

from app.storage.database import connect

# What the console shows before the key is copied: long enough to tell two keys apart in a list,
# short enough that a screenshot of the table is not a credential.
_PREFIX_LENGTH = 12

# How many live keys one account may hold. A key is a long-lived credential and nobody has fifty
# servers; without a cap a script creates a hundred thousand rows, and the list endpoint that reads
# them all is the second half of the same problem.
_MAX_KEYS_PER_ACCOUNT = 50

# How stale "last used" is allowed to be. A minute is invisible to a person and turns a write per
# request into at most one a minute per key.
_LAST_USED_GRANULARITY_SECONDS = 60

_LIVE_PREFIX = "sk_live_"


def _hash(key: str) -> str:
    """What gets stored. The key itself is never written anywhere."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def create(user_id: str, name: str, *, env: str = "live") -> dict[str, Any]:
    """Make a key. Returns the row and the one-time plaintext.

    The plaintext is in the returned dict under "key" and is not in the database, so a caller that
    drops it has lost it - which is the point.
    """
    owner = str(user_id or "").strip()
    if not owner:
        raise ValueError("a key needs an owner")

    label = str(name or "").strip()[:60] or "Untitled key"

    # No test keys until there is something for them to be a test of.
    #
    # A sk_test_ key authenticated exactly like a live one, so it spent real money - the one thing a
    # test key exists to avoid. Rather than mint a key that lies about what it is, the request is
    # refused until a sandbox exists to point it at.
    if str(env).strip().lower() == "test":
        raise ValueError(
            "test keys are not available yet: there is no sandbox for them to use, and a test key "
            "that spends real money is worse than none"
        )

    kind = "live"
    stem = _LIVE_PREFIX

    secret = secrets.token_hex(24)
    key = f"{stem}{secret}"
    identifier = str(uuid.uuid4())
    now = int(time.time())

    # The cap is checked inside the insert, not before it.
    #
    # A count on one connection and an insert on another is not atomic: two requests can both read
    # 49 and both insert, and the account ends with 51 keys. One statement cannot race with itself.
    #
    # It works on SQLite and Postgres alike because both accept INSERT ... SELECT ... WHERE.
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO api_keys (id, user_id, name, prefix, key_hash, env, revoked, created_at) "
            "SELECT ?, ?, ?, ?, ?, ?, 0, ? WHERE "
            "(SELECT COUNT(*) FROM api_keys WHERE user_id=? AND revoked=0) < ?",
            (
                identifier,
                owner,
                label,
                key[:_PREFIX_LENGTH],
                _hash(key),
                kind,
                now,
                owner,
                _MAX_KEYS_PER_ACCOUNT,
            ),
        )

        if cursor.rowcount == 0:
            raise ValueError(
                f"this account already has {_MAX_KEYS_PER_ACCOUNT} live keys; revoke one first"
            )

    return {
        "id": identifier,
        "name": label,
        "prefix": key[:_PREFIX_LENGTH],
        "env": kind,
        "revoked": False,
        "createdAt": now,
        "lastUsedAt": None,
        "key": key,
    }


def list_for(user_id: str) -> list[dict[str, Any]]:
    """Every key this user has made, newest first. No plaintext, ever."""
    owner = str(user_id or "").strip()
    if not owner:
        return []

    with connect() as connection:
        rows = connection.execute(
            "SELECT id, name, prefix, env, revoked, created_at, last_used_at "
            # Live keys first, then newest. Ordering by created_at alone let revoked keys push a
            # live one off the end of the list: sixty revoked keys made after it, and the key that
            # still works is not on the screen at all - so the console's revoke-all iterates what it
            # can see and leaves the one credential that matters.
            "FROM api_keys WHERE user_id=? ORDER BY revoked ASC, created_at DESC LIMIT ?",
            (owner, _MAX_KEYS_PER_ACCOUNT),
        ).fetchall()

    return [
        {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "prefix": str(row["prefix"]),
            "env": str(row["env"]),
            "revoked": bool(row["revoked"]),
            "createdAt": int(row["created_at"]),
            "lastUsedAt": int(row["last_used_at"]) if row["last_used_at"] is not None else None,
        }
        for row in rows
    ]


def revoke(user_id: str, key_id: str) -> bool:
    """Revoke one key. False when it is not this user's, or already gone.

    Scoped by user_id in the WHERE clause, not checked afterwards: a key id from someone else's
    account must not revoke anything, and the query is the place that cannot be forgotten.
    """
    owner = str(user_id or "").strip()
    identifier = str(key_id or "").strip()
    if not owner or not identifier:
        return False

    with connect() as connection:
        cursor = connection.execute(
            "UPDATE api_keys SET revoked=1 WHERE id=? AND user_id=? AND revoked=0",
            (identifier, owner),
        )
        return cursor.rowcount > 0


def authenticate(key: str) -> str | None:
    """The owner of a live key, or None.

    Unused by the console, which signs in with a Firebase token, but a key exists to be used: this
    is the read path that makes one worth creating, and it records last use so the console can show
    a key that is idle.
    """
    presented = str(key or "").strip()
    if not presented:
        return None

    with connect() as connection:
        row = connection.execute(
            "SELECT id, user_id, last_used_at FROM api_keys WHERE key_hash=? AND revoked=0",
            (_hash(presented),),
        ).fetchone()

        if row is None:
            return None

        # At most once a minute. This is the authentication path: a write on every request turns a
        # read into contention on the busiest row in the table, and "last used" is a figure a person
        # reads, not a timestamp anything measures.
        now = int(time.time())
        previous = row["last_used_at"]

        if previous is None or now - int(previous) >= _LAST_USED_GRANULARITY_SECONDS:
            connection.execute(
                "UPDATE api_keys SET last_used_at=? WHERE id=?",
                (now, str(row["id"])),
            )

    return str(row["user_id"])
