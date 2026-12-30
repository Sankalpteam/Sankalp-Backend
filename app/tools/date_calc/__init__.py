"""Date calculations: day of week, days between, add/subtract days."""
from __future__ import annotations
import json
from datetime import date, timedelta


def day_of_week(target_date: str) -> str:
    """Return the day of the week for a date string YYYY-MM-DD."""
    d = date.fromisoformat(target_date)
    return d.strftime("%A")


def days_between(start: str, end: str) -> int:
    """Return the number of days between two ISO date strings, inclusive."""
    a = date.fromisoformat(start)
    b = date.fromisoformat(end)
    return abs((b - a).days)


def add_days(target_date: str, n: int) -> str:
    """Add or subtract n days and return the new ISO date string."""
    d = date.fromisoformat(target_date) + timedelta(days=n)
    return d.isoformat()


def calculate(target_date, second, third=None):
    """day_of_week, days_between or add_days.

    calculate("2026-01-14", "day_of_week") - the weekday.
    calculate("2026-01-01", "2026-01-31", "days_between") - the days between two dates.
    calculate("2026-01-01", "add_days", 5) - five days later.
    """

    if third is None:
        action = str(second)
    elif str(third) == "days_between":
        action = "days_between"
    elif str(second) == "add_days":
        action = "add_days"
    else:
        action = str(third)

    if action == "day_of_week":
        return json.dumps({"result": day_of_week(target_date)}, sort_keys=True)

    if action == "days_between":
        return json.dumps({"result": days_between(target_date, str(second))}, sort_keys=True)

    if action == "add_days":
        return json.dumps({"result": add_days(target_date, int(third))}, sort_keys=True)

    raise ValueError("unknown action")
