"""The limits this deployment actually enforces.

The console asks for a list of tiers - free, paid, and so on. There is one: every account has the
same daily quota. Reporting three tiers because the screen has three boxes would put numbers on a
page that nobody is held to, which is worse than one honest row.

Both figures come from the code that enforces them, so changing the environment variable changes
what the screen says and what actually happens together.
"""
from __future__ import annotations

from typing import Any

from app.ai.execution import limits as chat_limits

_DAY_SECONDS = 86_400
# The most days any month has. The monthly figure is derived from the daily quota, and deriving it
# from 30 understates a 31-day month: 15,000 on the screen, 15,500 actually allowed. On a billing
# figure the error should round towards the customer, not away from them.
_DAYS_IN_MONTH = 31


def report() -> dict[str, Any]:
    """The single tier, its real numbers, and the burst window."""
    daily = chat_limits.daily_quota()

    return {
        "windowSeconds": _DAY_SECONDS,
        "burst": {
            # In-process, per instance - which is what makes a burst limit cheap and what makes it
            # not a global guarantee. The screen should not imply otherwise.
            "requests": getattr(chat_limits, "_burst")(),
            "scope": "per instance",
        },
        "tiers": [
            {
                "alias": "sankalp-free",
                "name": "Free",
                "requestsPerDay": daily,
                # Derived, and labelled as derived: 30 days at the daily quota.
                "requestsPerMonth": daily * _DAYS_IN_MONTH,
                "note": "Every account has the same daily quota today.",
            }
        ],
        # The console asks for this figure by name. It is the same quota, since there is one tier.
        "testKeyRequestsPerMonth": daily * _DAYS_IN_MONTH,
    }
