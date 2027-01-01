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

from app.shared.usage_window import WINDOW_SECONDS, window_bounds

router = APIRouter(tags=["usage"])


# The plans. Prices are deliberately absent from the backend: what a plan costs is a commercial
# decision and lives with the payments work, so this reports the allowance and names the plan rather
# than inventing a rupee figure that nobody agreed to.
_PLANS = (
    {"id": "free", "name": "Free", "current": True},
    {"id": "plus", "name": "Plus", "current": False},
    {"id": "pro", "name": "Pro", "current": False},
)


def _quota() -> int:
    """The same number the chat gate refuses at.

    Read from the gate rather than from a second variable: a screen that reports a limit the gate
    does not enforce is worse than no screen, because people plan around it.
    """
    from app.ai.execution import limits as chat_limits

    return chat_limits.daily_quota()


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
    plan_name = "Free"
    if "@" in user_id:
        try:
            from app.user.integrations import indoaccount

            section = await indoaccount.app_section(user_id) or {}
            plan_name = str(section.get("plan") or "").strip() or "Free"
        except Exception:
            pass

    return {
        "used": _used(user_id),
        "limit": limit,
        "window": key,
        "windowSeconds": WINDOW_SECONDS,
        "resetAt": ends,
        "plan": plan_name,
        "plans": list(_PLANS),
    }
