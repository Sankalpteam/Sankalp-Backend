"""More than one year of the calendar, and an honest answer when there is no year.

The gazette is published in November or December of the preceding year, so the 2027 list
does not exist yet. The tests hold both halves of that: a covered year answers from its
file, and an uncovered year says so and gives only the dates that cannot move.
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.tools.calendar.calendar import (
    covered_years,
    festival_answer,
    resolve_year,
)

INDIA = ZoneInfo("Asia/Kolkata")


def at(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 9, 0, tzinfo=INDIA)


def test_the_files_that_exist_are_the_years_that_answer() -> None:
    years = covered_years()

    assert 2026 in years
    assert years == tuple(sorted(years))


def test_a_question_without_a_year_uses_the_current_one() -> None:
    assert resolve_year("when is deepavali", at(2026, 6, 1).date()) == 2026
    assert resolve_year("2027 ugadi date", at(2026, 6, 1).date()) == 2027








def test_a_year_with_no_gazette_is_named_rather_than_guessed() -> None:
    answer = festival_answer("2028 ugadi date", now=at(2026, 10, 27))

    assert answer is not None
    assert "2028" in answer
    # No invented festival date: the year is not covered, so no Ugadi date appears.
    assert "2028-04" not in answer
    assert "not published yet" in answer


def test_an_uncovered_year_still_answers_the_dates_that_cannot_move() -> None:
    answer = festival_answer("2028 republic day", now=at(2026, 10, 27))

    assert answer is not None
    assert "2028-01-26" in answer
    assert "2028-08-15" in answer
    assert "2028-10-02" in answer


@pytest.mark.parametrize("year", [2024, 2028, 2030])
def test_boundary_years_do_not_crash(year: int) -> None:
    answer = festival_answer(f"{year} holidays", now=at(2026, 10, 27))

    assert answer is not None
    assert str(year) in answer
    assert f"{year}-01-26" in answer


def test_a_kannada_question_is_left_to_the_model() -> None:
    """The fast answer is English only, so a Kannada question goes to the model, which answers
    in Kannada - one language is not treated differently from the others."""

    assert festival_answer("2028 ರಲ್ಲಿ ದೀಪಾವಳಿ ಯಾವಾಗ", now=at(2026, 10, 27)) is None
    assert festival_answer("ದೀಪಾವಳಿ ಯಾವಾಗ 2026", now=at(2026, 10, 27)) is None


def test_a_year_alone_is_not_enough_to_hijack_ordinary_talk() -> None:
    # "2026" appears, but nothing about a festival or a holiday.
    assert festival_answer("2026 was a hard year for me", now=at(2026, 10, 27)) is None


def test_the_header_follows_the_resolved_date_not_the_wall_clock() -> None:
    """"Today:" must describe the date the question was resolved for.

    The header used to compare against datetime.now(), so a caller passing now= - which is
    how every other test in this file works - could get a range label on a single day, or
    "Today:" over a range, depending on what the clock said at the time.
    """
    today_answer = festival_answer("today festival", now=at(2026, 1, 14))
    assert today_answer is not None
    assert today_answer.startswith("Today:")

    # A range that ends today is not today.
    month_answer = festival_answer("this month holidays", now=at(2026, 10, 1))
    assert month_answer is not None
    assert not month_answer.startswith("Today:")
    assert month_answer.startswith("2026-10-01")


def test_a_week_answer_shows_a_day_once_not_once_per_state() -> None:
    """Thirty states keeping Karwa Chauth is one holiday, not thirty rows.

    The range answer took the first eight rows events_between returned, and those were one
    date repeated for eight states, so the rest of the week never appeared.
    """
    answer = festival_answer("this week holidays", now=at(2026, 10, 27))

    assert answer is not None
    assert answer.count("Date: 2026-10-29") == 1
    assert len({line for line in answer.splitlines() if line.startswith("Date: ")}) >= 2


def test_the_festival_tool_says_whether_a_day_is_a_public_holiday() -> None:
    """kind used to be null on every match: the calendar stores is_public_holiday."""
    from app.ai.execution.tools import _festival_lookup

    result = json.loads(_festival_lookup('{"festival": "deepavali", "year": 2026}'))

    assert result["matches"]
    assert result["matches"][0]["kind"] in {"public holiday", "restricted holiday"}
