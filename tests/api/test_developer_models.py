"""The model list is the deployment's configuration, not a typed-in catalogue."""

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
    signature = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{part(signature)}"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "m.sqlite3"))
    monkeypatch.setenv("INDOONE_AUTH_SECRET", SECRET)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], capture_output=True, check=True)

    from app.main import app

    return TestClient(app)


def test_the_list_follows_the_configured_model(client, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "some-model-v9")

    body = client.get("/v1/models", headers={"Authorization": f"Bearer {_token()}"}).json()

    assert body["data"][0]["model"] == "some-model-v9"
    assert body["data"][0]["default"] is True


def test_a_separate_tool_model_is_listed_too(client, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "text-model")
    monkeypatch.setenv("GEMINI_TOOL_MODEL", "tool-model")

    body = client.get("/v1/models", headers={"Authorization": f"Bearer {_token()}"}).json()

    assert [row["model"] for row in body["data"]] == ["text-model", "tool-model"]
