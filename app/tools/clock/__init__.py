"""The current date and time in any place, from the IANA timezone database.

No network call, no key and no model guess: the clock comes from the server and the
zone from the system's own timezone data. A city outside the small alias table is
matched to a timezone by its city name (for example Kolkata -> Asia/Kolkata), and
anything that cannot be matched is refused with a sentence that says what to give.
"""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

_INDIA = "Asia/Kolkata"

# Common city names that are not themselves IANA timezone names. India is listed
# because most users are here and the map is small on purpose.
_CITY_ZONES: dict[str, str] = {
    "india": _INDIA,
    "bengaluru": _INDIA,
    "bangalore": _INDIA,
    "mysuru": _INDIA,
    "mysore": _INDIA,
    "mumbai": _INDIA,
    "delhi": _INDIA,
    "new delhi": _INDIA,
    "chennai": _INDIA,
    "hyderabad": _INDIA,
    "kolkata": _INDIA,
    "pune": _INDIA,
    "ahmedabad": _INDIA,
    "kochi": _INDIA,
    "cochin": _INDIA,
    "coimbatore": _INDIA,
    "mangaluru": _INDIA,
    "mangalore": _INDIA,
    "hubballi": _INDIA,
    "belagavi": _INDIA,
    "dubai": "Asia/Dubai",
    "abu dhabi": "Asia/Dubai",
    "london": "Europe/London",
    "paris": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "new york": "America/New_York",
    "chicago": "America/Chicago",
    "los angeles": "America/Los_Angeles",
    "toronto": "America/Toronto",
    "tokyo": "Asia/Tokyo",
    "singapore": "Asia/Singapore",
    "hong kong": "Asia/Hong_Kong",
    "kuala lumpur": "Asia/Kuala_Lumpur",
    "sydney": "Australia/Sydney",
    "riyadh": "Asia/Riyadh",
    "doha": "Asia/Qatar",
    "kathmandu": "Asia/Kathmandu",
    "dhaka": "Asia/Dhaka",
    "colombo": "Asia/Colombo",
}


@lru_cache(maxsize=1)
def _zones() -> dict[str, str]:
    """Every IANA zone name, keyed by its lower-case form."""
    return {name.casefold(): name for name in available_timezones()}


def _resolve(place: str) -> tuple[str, str]:
    """Return (IANA zone name, label) for a place the user named."""
    text = " ".join(str(place or "").split()).strip()
    if not text:
        return _INDIA, "India"

    zones = _zones()
    direct = zones.get(text.casefold())
    if direct:
        return direct, text

    key = text.casefold().rstrip(".")
    mapped = _CITY_ZONES.get(key)
    if mapped:
        return mapped, text

    # A bare city name that is the last part of one or more zone names, for example
    # "kolkata" -> Asia/Kolkata. When the name is ambiguous, say so rather than guess.
    tail = key.replace(" ", "_")
    matches = sorted(
        name for zone, name in zones.items() if zone.rsplit("/", 1)[-1] == tail
    )
    if len(matches) == 1:
        return matches[0], text
    if len(matches) > 1:
        raise ValueError(
            f"{text!r} matches more than one timezone: {', '.join(matches[:6])}. "
            "Give the full timezone name, for example Asia/Kolkata."
        )
    raise ValueError(
        f"No timezone found for {text!r}. Give a city like Bengaluru or London, "
        "or an IANA timezone like Asia/Kolkata."
    )


def current_time(place: str = "") -> str:
    """The current date and time in `place`, as JSON text.

    An empty place means India time (Asia/Kolkata), which is what "what time is it"
    means for most users without a city in the message.
    """
    zone_name, label = _resolve(place)
    zone = ZoneInfo(zone_name)
    now = datetime.now(zone)
    offset = now.utcoffset()
    total_minutes = int(offset.total_seconds() // 60) if offset is not None else 0
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return json.dumps(
        {
            "place": label,
            "timezone": zone_name,
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M"),
            "weekday": now.strftime("%A"),
            "utc_offset": f"{sign}{hours:02d}:{minutes:02d}",
        },
        ensure_ascii=False,
        sort_keys=True,
    )
