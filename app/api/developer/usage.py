"""Usage, from the trace rows that already record it.

Nothing new is stored: every chat turn writes a `turn_trace` row with its tokens, its cost and the
tool it chose. This aggregates those, which means the number a developer sees is the number that was
actually spent.

Months are Indian months. A boundary at UTC midnight would put the last five and a half hours of a
month into the next one, and the bill would disagree with the calendar.
"""
from __future__ import annotations

from typing import Any

from app.storage.database import connect

# IST is UTC+5:30 and has no daylight saving, so a fixed offset is exact.
_IST_OFFSET_SECONDS = 5 * 3600 + 1800


# How far back the usage screen is allowed to look. A year, plus one so the oldest month it shows is
# whole rather than cut at the start of the window.
_MONTHS_KEPT = 13


def _months_ago(count: int) -> str:
    """A cutoff in the same text format the column holds."""
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc)
    year, month = now.year, now.month - count

    while month <= 0:
        month += 12
        year -= 1

    return f"{year:04d}-{month:02d}-01"


# How many individual turns the log screen shows. It renders a table of rows, not a summary, so it
# needs the turns themselves - and a page of them is enough to see what happened.
_RECENT_TURNS = 100


def recent(user_id: str) -> list[dict[str, Any]]:
    """The last few turns, newest first, in the shape the log screen reads.

    The screen was written against a `recent` key this endpoint never returned, so it rendered an
    empty table with no error: `(body.recent || [])` is silent about a shape that never arrived.
    """
    owner = str(user_id or "").strip()
    if not owner:
        return []

    with connect() as connection:
        rows = connection.execute(
            "SELECT id, created_at, tool_chosen, input_tokens, output_tokens, cost_paise, outcome "
            "FROM turn_trace WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (owner, _RECENT_TURNS),
        ).fetchall()

    out: list[dict[str, Any]] = []
    for row in rows:
        seconds = _seconds(row["created_at"])
        out.append(
            {
                "id": str(row["id"]),
                "at": seconds,
                "alias": str(row["tool_chosen"] or "").split(":", 1)[0] or "—",
                "inputTokens": int(row["input_tokens"] or 0),
                "outputTokens": int(row["output_tokens"] or 0),
                "status": "ok" if str(row["outcome"] or "") == "ok" else "bad",
            }
        )
    return out


def _month_key(created_at: object) -> str:
    """The month an IST user would call this, as YYYY-MM.

    ``created_at`` is a text timestamp in this table, not unix seconds - which I assumed, and the
    endpoint crashed with ValueError the first time it met a real row. The tests passed because they
    inserted integers, so the fixture did not match the database it was standing in for.

    Both shapes are accepted now, because both have existed in this schema at different times and a
    reader should not care which one it is looking at.
    """
    import datetime
    import time

    stamp = _seconds(created_at)
    shifted = time.gmtime(stamp + _IST_OFFSET_SECONDS)
    return f"{shifted.tm_year:04d}-{shifted.tm_mon:02d}"


def _seconds(created_at: object) -> int:
    """A timestamp as unix seconds, whichever of the two shapes this column holds."""
    import datetime

    raw = created_at

    if isinstance(raw, (int, float)):
        seconds = int(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        try:
            seconds = int(text)
        except ValueError:
            parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=datetime.timezone.utc)
            seconds = int(parsed.timestamp())
    else:
        raise ValueError(f"unreadable created_at: {raw!r}")

    return seconds


def for_user(user_id: str) -> dict[str, dict[str, Any]]:
    """Every month this user has spent anything in, keyed YYYY-MM.

    A month with no turns is absent rather than zeroed: the console asks for a specific month and
    shows zeroes when it is missing, so inventing empty months here would only add rows to ignore.
    """
    owner = str(user_id or "").strip()
    if not owner:
        return {}

    with connect() as connection:
        # Thirteen months, not everything ever written.
        #
        # This read every trace row the account had ever produced and aggregated them in Python, so
        # a developer with a hundred thousand turns loaded a hundred thousand rows into memory to
        # produce twelve numbers. The screen only ever asks for recent months.
        #
        # created_at is ISO text, and ISO text compares chronologically, so a string comparison is a
        # date comparison here - which keeps this working on both SQLite and Postgres without a
        # dialect branch.
        cutoff = _months_ago(_MONTHS_KEPT)

        rows = connection.execute(
            "SELECT created_at, input_tokens, output_tokens, cost_paise, tool_chosen "
            "FROM turn_trace WHERE user_id=? AND created_at >= ?",
            (owner, cutoff),
        ).fetchall()

    months: dict[str, dict[str, Any]] = {}

    for row in rows:
        key = _month_key(row["created_at"])
        month = months.setdefault(
            key,
            {
                "requests": 0,
                "inputTokens": 0,
                "outputTokens": 0,
                "spentPaise": 0,
                "byAlias": {},
            },
        )

        month["requests"] += 1
        month["inputTokens"] += int(row["input_tokens"] or 0)
        month["outputTokens"] += int(row["output_tokens"] or 0)
        month["spentPaise"] += int(row["cost_paise"] or 0)

        tool = str(row["tool_chosen"] or "").strip()
        if tool:
            alias = tool.split(":", 1)[0]
            month["byAlias"][alias] = month["byAlias"].get(alias, 0) + 1

    return months
