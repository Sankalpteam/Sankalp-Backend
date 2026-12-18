"""A festival question without a year must not answer with a year that has passed."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.user.plugins.inbuilt.festivals import calendar


def test_without_a_year_the_current_year_wins() -> None:
    """"Omit for the nearest" returned the first match in file order.

    That is the earliest year on disk, so in December 2026 a question about Deepavali answered
    2025-10-22 - a date more than a year in the past, stated confidently.
    """
    this_year = datetime.now(timezone.utc).year
    found = calendar.find_by_name("deepavali")

    assert found, "the calendar has Deepavali"
    assert all(str(item["date"]).startswith(str(this_year)) for item in found), found


def test_a_year_that_is_asked_for_is_still_honoured() -> None:
    found = calendar.find_by_name("deepavali", year=2025)

    assert found
    assert all(str(item["date"]).startswith("2025") for item in found)
