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


def test_health_fails_when_the_database_cannot_open(monkeypatch) -> None:
    """It returned a literal {"status": "ok"}.

    An unwritable path answered 200, so a deploy check, a load balancer and an uptime monitor all
    saw green while every request that touched storage failed.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", "/nonexistent-dir/x.sqlite3")

    from app.main import app

    response = TestClient(app).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unreachable"
