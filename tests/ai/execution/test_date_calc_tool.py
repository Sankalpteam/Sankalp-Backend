"""date_calc: day of week, days between, add/subtract days.

The tool is local and key-free, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import json

import pytest

from app.tools.date_calc import calculate


def test_date_calc_day_of_week() -> None:
    result = json.loads(calculate("2026-01-14", "day_of_week"))
    assert result["result"] == "Wednesday"


def test_date_calc_days_between() -> None:
    result = json.loads(calculate("2026-01-01", "2026-01-31", "days_between"))
    assert result["result"] == 30


def test_date_calc_add_days() -> None:
    result = json.loads(calculate("2026-01-01", "add_days", 5))
    assert result["result"] == "2026-01-06"


def test_date_calc_invalid_date_raises() -> None:
    with pytest.raises(ValueError, match="No such3Dmonth"):
        calculate("2026-13-01", "day_of_week")


def test_date_calc_unknown_action_raises() -> None:
    with pytest.raises(ValueError, match="unknown action"):
        calculate("2026-01-01", "unknown", 0)
