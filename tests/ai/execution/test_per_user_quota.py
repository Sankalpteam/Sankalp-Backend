"""The per-user daily quota: it counts, it refuses, and a broken store says so."""

from __future__ import annotations

import pytest

from app.ai.execution import limits
from app.storage.migrations import ensure_schema


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))
    monkeypatch.setenv("INDOONE_CHAT_RATE_PER_MINUTE", "1000")
    monkeypatch.setenv("INDOONE_CHAT_RATE_BURST", "1000")
    monkeypatch.setenv("INDOONE_CHAT_LIMITS_ENABLED", "1")
    ensure_schema()
    limits.reset_burst_state()
    limits.reset_quota_failure_log()


def test_the_quota_counts_and_then_refuses(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_CHAT_DAILY_QUOTA", "3")

    allowed = [limits.admit("user-one").allowed for _ in range(5)]

    assert allowed == [True, True, True, False, False]
    assert limits.usage_today("user-one") == 5


def test_one_users_quota_does_not_touch_another(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_CHAT_DAILY_QUOTA", "1")

    assert limits.admit("user-one").allowed is True
    assert limits.admit("user-one").allowed is False
    assert limits.admit("user-two").allowed is True


def test_a_refused_request_says_when_it_resets(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_CHAT_DAILY_QUOTA", "1")
    limits.admit("user-one")

    refusal = limits.admit("user-one")

    assert refusal.allowed is False
    assert refusal.retry_after > 0
    assert "today's message limit" in refusal.message


def test_a_broken_store_is_logged_rather_than_silently_disabling_the_quota(
    monkeypatch, caplog
) -> None:
    """It used to swallow the failure: the limit existed on paper and enforced nothing."""

    def broken():
        raise RuntimeError("the store is gone")

    monkeypatch.setattr(limits, "database", broken)

    with caplog.at_level("WARNING", logger="sankalp.limits"):
        admission = limits.admit("user-one")

    assert admission.allowed is True, "a broken store must not lock every user out"
    assert any("not being enforced" in record.getMessage() for record in caplog.records)


def test_the_failure_is_logged_once_not_per_request(monkeypatch, caplog) -> None:
    def broken():
        raise RuntimeError("the store is gone")

    monkeypatch.setattr(limits, "database", broken)

    with caplog.at_level("WARNING", logger="sankalp.limits"):
        for _ in range(5):
            limits.admit("user-one")

    warnings = [r for r in caplog.records if "not being enforced" in r.getMessage()]
    assert len(warnings) == 1
