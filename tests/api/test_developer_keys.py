"""The developer console's key screen: create, list, revoke, and nobody else's."""

from __future__ import annotations

import base64
import hashlib
import hmac
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

SECRET = "x" * 32


def _token(user: str) -> str:
    def part(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    payload = f"{part(user.encode())}.{part(str(int(time.time())).encode())}"
    signature = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{part(signature)}"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    database = str(tmp_path / "keys.sqlite3")
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", database)
    monkeypatch.setenv("INDOONE_AUTH_SECRET", SECRET)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        check=True,
    )

    from app.main import app

    return TestClient(app)


def _h(user: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(user)}"}


def test_a_created_key_is_returned_once_and_listed_without_it(client) -> None:
    """The console shows the key at creation and never again.

    Only a hash is stored: a table of live credentials is a table that leaks them.
    """
    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "Production server"})

    assert created.status_code == 200
    body = created.json()
    assert body["key"].startswith("sk_live_")
    assert body["prefix"] == body["key"][:12]

    listed = client.get("/v1/keys", headers=_h("u1")).json()["keys"]
    assert len(listed) == 1
    row = next(iter(listed.values()))
    assert "key" not in row, "the plaintext must never come back"


def test_another_account_cannot_see_or_revoke_a_key(client) -> None:
    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "mine"}).json()

    assert client.get("/v1/keys", headers=_h("u2")).json()["keys"] == {}

    refused = client.post("/v1/keys/revoke", headers=_h("u2"), json={"key_id": created["id"]})
    assert refused.status_code == 404


def test_revoking_marks_the_key_revoked(client) -> None:
    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "mine"}).json()

    assert client.post("/v1/keys/revoke", headers=_h("u1"), json={"key_id": created["id"]}).status_code == 200

    row = next(iter(client.get("/v1/keys", headers=_h("u1")).json()["keys"].values()))
    assert row["revoked"] is True


def test_a_name_of_spaces_is_refused(client) -> None:
    assert client.post("/v1/keys", headers=_h("u1"), json={"name": "   "}).status_code == 422


def test_a_key_authenticates_and_a_revoked_one_does_not(client) -> None:
    """A key that nothing accepts is a key with no purpose.

    The authenticate path existed in the store and nothing called it: a developer could mint a key,
    copy it, and have nowhere to use it.
    """
    from app.api.security.auth import extract_principal

    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "server"}).json()

    assert extract_principal(f"Bearer {created['key']}") == "u1"

    client.post("/v1/keys/revoke", headers=_h("u1"), json={"key_id": created["id"]})

    with pytest.raises(ValueError):
        extract_principal(f"Bearer {created['key']}")


def test_an_unknown_key_is_refused(client) -> None:
    from app.api.security.auth import extract_principal

    with pytest.raises(ValueError):
        extract_principal("Bearer sk_live_thiswasneverissued")


def test_an_api_key_cannot_manage_api_keys(client) -> None:
    """A key that can mint a key turns one leak into a permanent one.

    Revoke the key you found and the attacker still has the one it made.
    """
    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "server"}).json()
    key_headers = {"Authorization": f"Bearer {created['key']}"}

    assert client.get("/v1/keys", headers=key_headers).status_code == 403
    assert client.post("/v1/keys", headers=key_headers, json={"name": "second"}).status_code == 403

    # A session still can, or the console would be unusable.
    assert client.post("/v1/keys", headers=_h("u1"), json={"name": "second"}).status_code == 200


def test_an_account_cannot_hold_unlimited_keys(client) -> None:
    """Without a cap a script creates a hundred thousand rows.

    The list endpoint reading them all is the second half of the same problem.
    """
    codes = [client.post("/v1/keys", headers=_h("u1"), json={"name": f"k{i}"}).status_code for i in range(52)]

    assert codes.count(200) == 50
    assert codes.count(409) == 2


def test_revoking_makes_room_for_another(client) -> None:
    created = [client.post("/v1/keys", headers=_h("u1"), json={"name": f"k{i}"}).json() for i in range(50)]

    assert client.post("/v1/keys", headers=_h("u1"), json={"name": "one too many"}).status_code == 409

    client.post("/v1/keys/revoke", headers=_h("u1"), json={"key_id": created[0]["id"]})

    assert client.post("/v1/keys", headers=_h("u1"), json={"name": "now there is room"}).status_code == 200


def test_last_used_is_written_at_most_once_a_minute(client) -> None:
    """The authentication path was writing to the database on every request.

    That turns a read into contention on the busiest row in the table, and "last used" is a figure a
    person reads rather than a timestamp anything measures.
    """
    from app.api.developer import keys as key_store

    created = client.post("/v1/keys", headers=_h("u1"), json={"name": "server"}).json()

    from app.storage.database import connect

    fresh = int(time.time())

    with connect() as connection:
        connection.execute("UPDATE api_keys SET last_used_at=? WHERE id=?", (fresh, created["id"]))

    # A recent timestamp stays put: no write on this call.
    assert key_store.authenticate(created["key"]) == "u1"

    with connect() as connection:
        unchanged = connection.execute(
            "SELECT last_used_at FROM api_keys WHERE id=?", (created["id"],)
        ).fetchone()[0]

    assert int(unchanged) == fresh, "a fresh timestamp must not be rewritten"

    # A stale one is refreshed.
    with connect() as connection:
        connection.execute("UPDATE api_keys SET last_used_at=? WHERE id=?", (fresh - 120, created["id"]))

    assert key_store.authenticate(created["key"]) == "u1"

    with connect() as connection:
        refreshed = connection.execute(
            "SELECT last_used_at FROM api_keys WHERE id=?", (created["id"],)
        ).fetchone()[0]

    assert int(refreshed) > fresh - 120


def test_a_test_key_is_refused_until_there_is_a_sandbox(client) -> None:
    """A sk_test_ key authenticated exactly like a live one, so it spent real money.

    That is the one thing a test key exists to avoid.
    """
    refused = client.post("/v1/keys", headers=_h("u1"), json={"name": "t", "env": "test"})

    assert refused.status_code == 409
    # The app's error shape, not FastAPI's default: this file was reading "detail" and the body has
    # always been {code, message}.
    assert "sandbox" in str(refused.json().get("message") or refused.json())

    assert client.post("/v1/keys", headers=_h("u1"), json={"name": "live"}).status_code == 200


def test_the_cap_is_enforced_inside_the_insert(client) -> None:
    """A count on one connection and an insert on another is not atomic.

    Two requests can both read 49 and both insert, and the account ends with 51 keys. One statement
    cannot race with itself.
    """
    import threading

    from app.api.developer import keys as key_store

    for index in range(49):
        key_store.create("u1", f"k{index}")

    outcomes: list[str] = []

    def attempt() -> None:
        try:
            key_store.create("u1", "race")
            outcomes.append("ok")
        except ValueError:
            outcomes.append("refused")

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert outcomes.count("ok") == 1
    assert len(key_store.list_for("u1")) == 50


def test_a_live_key_is_never_pushed_off_the_list_by_revoked_ones(client) -> None:
    """Ordering by created_at alone let revoked keys hide a live one.

    Sixty revoked keys made after it, and the key that still works is not on the screen at all - so
    the console's revoke-all iterates what it can see and leaves the one credential that matters.
    """
    from app.api.developer import keys as key_store

    live = key_store.create("u1", "the live one")
    for index in range(60):
        stale = key_store.create("u1", f"old{index}")
        key_store.revoke("u1", stale["id"])

    rows = key_store.list_for("u1")

    assert len(rows) == 50
    assert any(row["id"] == live["id"] for row in rows), "a live key must stay visible"
    assert rows[0]["revoked"] is False
