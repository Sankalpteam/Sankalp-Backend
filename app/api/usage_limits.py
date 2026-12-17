"""Usage and plans, for the screen that shows a person what they have left.

The window is five hours, not a day. A daily allowance spent by lunchtime leaves someone waiting
until midnight for no reason they can see; five hours resets while they are still at their desk.

The count is the one already written by the chat gate - usage_counters - so this screen and the
refusal both read the same number. Two counters would eventually disagree, and the one on screen is
the one people believe.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Request

router = APIRouter(tags=["usage"])

WINDOW_SECONDS = 5 * 60 * 60

# The plans. Prices are deliberately absent from the backend: what a plan costs is a commercial
# decision and lives with the payments work, so this reports the allowance and names the plan rather
# than inventing a rupee figure that nobody agreed to.
_PLANS = (
    {"id": "free", "name": "Free", "limit": "50 messages every 5 hours", "current": True},
    {"id": "plus", "name": "Plus", "limit": "500 messages every 5 hours", "current": False},
    {"id": "pro", "name": "Pro", "limit": "Unlimited messages", "current": False},
)


def _quota() -> int:
    """The same number the chat gate refuses at.

    Read from the gate rather than from a second variable: a screen that reports a limit the gate
    does not enforce is worse than no screen, because people plan around it.
    """
    from app.ai.execution import limits as chat_limits

    return chat_limits.daily_quota()


def window_bounds(now: float | None = None) -> tuple[str, int]:
    """The key for this five-hour window, and the unix second it ends.

    Anchored to the epoch rather than to the first message: a window that starts when you do would
    never let two people compare, and would slide every time someone wrote.
    """
    stamp = int(now if now is not None else time.time())
    index = stamp // WINDOW_SECONDS
    ends = (index + 1) * WINDOW_SECONDS
    return f"w{index}", ends


def _used(user_id: str) -> int:
    from app.storage.database import connect

    key, _ = window_bounds()

    with connect() as connection:
        row = connection.execute(
            "SELECT used FROM usage_counters WHERE subject=? AND window_key=?",
            (user_id, key),
        ).fetchone()

    return int(row["used"]) if row else 0


@router.get("/usage/limits")
async def usage_limits(request: Request) -> dict[str, object]:
    user_id = str(getattr(request.state, "principal_id", "")).strip()

    if not user_id:
        from fastapi import HTTPException

        raise HTTPException(status_code=401, detail="authenticated user required")

    key, ends = window_bounds()
    limit = _quota()

    return {
        "used": _used(user_id),
        "limit": limit,
        "window": key,
        "windowSeconds": WINDOW_SECONDS,
        "resetAt": ends,
        "plan": "Free",
        "plans": list(_PLANS),
    }
