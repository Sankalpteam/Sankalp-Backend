"""The audio endpoint: it needs a form parser, and it needs a size limit."""

from __future__ import annotations

import base64
import tempfile
import hashlib
import hmac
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
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "ok.sqlite3"))
    monkeypatch.setenv("INDOONE_AUTH_SECRET", SECRET)

    from app.shared.voice import gateway

    monkeypatch.setattr(gateway, "voice_enabled", lambda: True)

    from app.main import app

    return TestClient(app)


def test_an_empty_upload_is_a_bad_request(client) -> None:
    # A file this test owns and closes. Passing raw bytes made the client spool its own temporary
    # file and never close it, and this suite runs with -W error, where a leaked handle fails the
    # run. The leak was the request body, so the request body is what changed.
    with tempfile.NamedTemporaryFile(suffix=".wav") as audio:
        audio.write(b"")
        audio.flush()
        with open(audio.name, "rb") as handle:
            response = client.post(
                "/voice/transcribe",
                headers={"Authorization": f"Bearer {_token()}"},
                files={"audio": ("a.wav", handle, "audio/wav")},
            )

    assert response.status_code == 400


def test_an_oversized_upload_is_refused_before_it_is_read(client) -> None:
    """It called .read() on a raw upload with no size check at all.

    A 1 GB post was read into memory on a box with far less. Its twin at /api/voice/transcribe
    declares a 16 MB cap in its model; this one, being a second implementation of the same
    operation, had none.
    """
    response = client.post(
        "/voice/transcribe",
        headers={"Authorization": f"Bearer {_token()}"},
        files={"audio": ("a.wav", b"x" * 17_000_000, "audio/wav")},
    )

    assert response.status_code == 413
