"""Health must not say ok when the database cannot be written."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_health_is_ok_when_the_database_opens(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "ok.sqlite3"))

    from app.main import app

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_fails_when_the_database_cannot_open(monkeypatch, tmp_path) -> None:
    """It returned a literal {"status": "ok"}.

    An unwritable path answered 200, so a deploy check, a load balancer and an uptime monitor all
    saw green while every request that touched storage failed.
    """
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(blocker / "x.sqlite3"))

    from app.main import app

    response = TestClient(app).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unreachable"


def test_the_kingdom_status_code_agrees_with_the_body(monkeypatch, tmp_path) -> None:
    """It answered 200 whatever the fleet said.

    This endpoint is public, because a monitor has no token - so a monitor polling it saw green
    while the JSON said CRITICAL.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "ok.sqlite3"))

    from app.main import app

    response = TestClient(app).get("/health/kingdom")
    body = response.json()

    if body["status"] == "CRITICAL":
        assert response.status_code == 503
    else:
        assert response.status_code == 200
