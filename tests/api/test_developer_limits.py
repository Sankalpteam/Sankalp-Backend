"""The limits screen reports what is enforced, not a tier table it wishes existed."""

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


def _token() -> str:
    def part(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    payload = f"{part(b'u1')}.{part(str(int(time.time())).encode())}"
    return f"{payload}.{part(hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest())}"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "l.sqlite3"))
    monkeypatch.setenv("INDOONE_AUTH_SECRET", SECRET)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], capture_output=True, check=True)

    from app.main import app

    return TestClient(app)


def test_the_numbers_follow_the_configuration(client, monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_CHAT_DAILY_QUOTA", "42")

    body = client.get("/v1/limits", headers={"Authorization": f"Bearer {_token()}"}).json()

    assert body["tiers"][0]["requestsPerDay"] == 42
    assert body["tiers"][0]["requestsPerMonth"] == 42 * 30


def test_there_is_one_tier_and_it_is_the_real_one(client) -> None:
    """Three boxes on the screen is not three tiers in the product."""
    body = client.get("/v1/limits", headers={"Authorization": f"Bearer {_token()}"}).json()

    assert len(body["tiers"]) == 1
    assert body["tiers"][0]["alias"] == "sankalp-free"
    assert body["windowSeconds"] == 86_400
