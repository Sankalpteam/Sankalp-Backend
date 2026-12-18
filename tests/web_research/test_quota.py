"""The monthly allowance for paid search providers.

Both cases here were live: the cap was decided by reading and then writing, so concurrent
requests all saw room, and the month was UTC while the customer reads the bill in India.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.tools.web_research import quota


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(quota, "DEFAULT_DB_PATH", tmp_path / "q.db")
    monkeypatch.setenv("INDOONE_TAVILY_API_KEY", "k")
    return tmp_path / "q.db"


def test_the_cap_holds_under_concurrency(fresh_db, monkeypatch):
    """Read-then-write let two requests both see used = limit - 1 and both count.

    A cap of ten granted thirty-three under forty threads - and every one of those is a paid call
    to a search provider.
    """
    monkeypatch.setenv("INDOONE_TAVILY_MONTHLY_LIMIT", "10")

    granted = []
    lock = threading.Lock()

    def hit():
        allowed = quota.take_tavily_credit()
        with lock:
            granted.append(allowed)

    threads = [threading.Thread(target=hit) for _ in range(40)]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sum(granted) == 10, f"the cap is 10 but {sum(granted)} were granted"


def test_a_spent_allowance_stays_spent(fresh_db, monkeypatch):
    monkeypatch.setenv("INDOONE_TAVILY_MONTHLY_LIMIT", "2")

    assert quota.take_tavily_credit() is True
    assert quota.take_tavily_credit() is True
    assert quota.take_tavily_credit() is False
    assert quota.take_tavily_credit() is False


def test_no_key_means_no_credit(fresh_db, monkeypatch):
    monkeypatch.delenv("INDOONE_TAVILY_API_KEY", raising=False)

    assert quota.take_tavily_credit() is False


def test_the_allowance_month_is_indian():
    """A month is the month the customer reads the bill in, not the one UTC happens to be in."""
    ist = timezone(timedelta(hours=5, minutes=30))

    assert quota._month() == datetime.now(ist).strftime("%Y-%m")
