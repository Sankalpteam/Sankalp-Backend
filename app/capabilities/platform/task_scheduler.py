from __future__ import annotations

import re
from dataclasses import dataclass

_ALLOWED_MISFIRE_POLICIES = frozenset({"skip", "run_once"})

# Shapes that mean something to a scheduler. Anything else is refused rather than stored: a
# schedule that cannot be read is worse than no schedule, because the assistant reports it as
# arranged and nothing ever runs.
_CRON = re.compile(
    r"^\s*(?:[0-9*/,:-]+\s+){4,5}[0-9*/,:-]+\s*$"
)
_INTERVAL = re.compile(
    r"\b(?:every|each)\s+(?:\d+\s*)?(?:second|minute|hour|day|week|month)s?\b", re.IGNORECASE
)
_DAILY_AT = re.compile(
    r"\b(?:every\s+day|daily|tomorrow|today|tonight)\b.*?\d", re.IGNORECASE
)
_WEEKLY_AT = re.compile(
    r"\b(?:every\s+)?(?:mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday|day)?\b.*?\d",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b", re.IGNORECASE)


@dataclass(frozen=True)
class ScheduleDecision:
    enabled: bool
    schedule: str
    timezone: str = "UTC"
    misfire_policy: str = "skip"
    retry_limit: int = 3


def validate_schedule(schedule: str) -> str:
    value = schedule.strip()
    if not value:
        raise ValueError("schedule cannot be empty")
    if len(value) > 512:
        raise ValueError("schedule exceeds maximum length")

    # It used to accept anything under 512 characters. "asdfgh" came back as a valid schedule
    # with enabled: true, so the assistant told the user it had been arranged and nothing could
    # ever run. A schedule has to name a time or a repeat.
    looks_like_cron = bool(_CRON.match(value))
    has_repeat = bool(_INTERVAL.search(value))
    has_daily = bool(_DAILY_AT.search(value))
    has_weekly = bool(_WEEKLY_AT.search(value))
    has_clock = bool(_CLOCK.search(value))

    if not (looks_like_cron or has_repeat or has_daily or has_weekly or has_clock):
        raise ValueError(
            "That is not a schedule I can read. Give a time, for example 'tomorrow 9am', "
            "'every Monday 8am', 'every 30 minutes', or a cron expression like '0 9 * * *'."
        )

    return value


def build_schedule(
    schedule: str,
    timezone: str = "UTC",
    retry_limit: int = 3,
    misfire_policy: str = "skip",
) -> ScheduleDecision:
    normalized = validate_schedule(schedule)
    zone = timezone.strip() or "UTC"
    if len(zone) > 64:
        raise ValueError("timezone exceeds maximum length")
    if retry_limit < 0 or retry_limit > 20:
        raise ValueError("retry_limit must be between 0 and 20")
    policy = misfire_policy.strip().lower() or "skip"
    if policy not in _ALLOWED_MISFIRE_POLICIES:
        raise ValueError("misfire_policy must be skip or run_once")
    return ScheduleDecision(True, normalized, zone, policy, retry_limit)
