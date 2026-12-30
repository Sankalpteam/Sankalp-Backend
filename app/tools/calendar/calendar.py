"""A festival and holiday answer that costs no tokens and invents nothing.

Festival dates cannot be computed - they follow a lunar calendar and a state gazette - so
they live in per-year data files with their source recorded, and the answer is read from
them. A model asked for "when is Deepavali" will produce a confident date; this will
produce the date in the file, or say that the year is not covered yet.

Years are discovered from the files rather than hard-coded: `data/<country>_calendar_YYYY.json`
is read at first use, so adding a year is adding a file. That matters because the Karnataka
gazette is published in November or December of the *preceding* year - the 2027 list does not
exist yet, and inventing it would be worse than saying so.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from app.ai.execution.text_match import is_pleasantry, mentions, subject_of, words

INDIA = ZoneInfo("Asia/Kolkata")

def _data_directory() -> Path:
    """The repository's data/ folder, wherever this module has moved to.

    This was parents[3], which was right while the file sat at app/plugins/festivals/. Moving the
    plugin one level deeper made it point at the wrong folder and the calendar went silent - every
    festival question answered with nothing. Counting levels from a file that moves is a trap; the
    marker is the folder itself.
    """
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "data"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parents[3] / "data"


_DATA_DIR = _data_directory()
_DATA_PATTERN = "*_calendar_*.json"

# Holidays fixed by statute: the same date every year, in every year. These can be answered
# for a year the gazette has not reached yet, because they cannot move.
_FIXED_NATIONAL = (
    {"month": 1, "day": 26, "name_en": "Republic Day", "name_kn": "ಗಣರಾಜ್ಯೋತ್ಸವ"},
    {"month": 8, "day": 15, "name_en": "Independence Day", "name_kn": "ಸ್ವಾತಂತ್ರ್ಯ ದಿನ"},
    {"month": 10, "day": 2, "name_en": "Gandhi Jayanti", "name_kn": "ಗಾಂಧಿ ಜಯಂತಿ"},
)

# How people actually ask, in English, Kannada and Kanglish.
_TODAY = re.compile(r"\b(today|ivattu|ivathu|inda)\b|ಇಂದು|ಈ\s*ದಿನ", re.IGNORECASE)
_TOMORROW = re.compile(r"\b(tomorrow|naale|nale)\b|ನಾಳೆ", re.IGNORECASE)
_WEEK = re.compile(r"\b(this\s+week|e\s*vara|ee\s*vara)\b|ಈ\s*ವಾರ", re.IGNORECASE)
_MONTH = re.compile(r"\b(this\s+month|e\s*tingalu|ee\s*tingalu)\b|ಈ\s*ತಿಂಗಳು", re.IGNORECASE)
_EVENT_WORD = re.compile(
    r"\b(festival|festivals|holiday|holidays|habba|habbha|function)\b|"
    r"function\s*ede|ರಜೆ|ಹಬ್ಬ|ಹಬ್ಬಗಳು|ಸಮಾರಂಭ",
    re.IGNORECASE,
)
_WHEN = re.compile(r"\b(when|yavaga)\b|yavaga\s*ide|ಯಾವಾಗ", re.IGNORECASE)
_YEAR = re.compile(r"\b(20\d{2})\b")

# Names as people type them, mapped to the name in the file. Only aliases that mean the
# same festival - never a guess at a different one.
_ALIASES = {
    "deepavali": "deepavali",
    "diwali": "deepavali",
    "ದೀಪಾವಳಿ": "deepavali",
    "ugadi": "ugadi",
    "ಯುಗಾದಿ": "ugadi",
    "ganesh": "ganesh chaturthi",
    "vinayaka": "ganesh chaturthi",
    "ಗಣೇಶ": "ganesh chaturthi",
    "dasara": "vijayadasami",
    "dussehra": "vijayadasami",
    "vijayadasami": "vijayadasami",
    "ವಿಜಯದಶಮಿ": "vijayadasami",
    "rajyotsava": "kannada rajyotsava",
    # People say "raja" for Rajyotsava and never the whole word: "naale raja na?" is the
    # question this app is asked every November.
    "raja": "kannada rajyotsava",
    "ರಾಜ": "kannada rajyotsava",
    "ಕನ್ನಡ ರಾಜ್ಯೋತ್ಸವ": "kannada rajyotsava",
    "christmas": "christmas",
    "ಕ್ರಿಸ್ಮಸ್": "christmas",
    "sankranti": "makara sankranti",
    "ಸಂಕ್ರಾಂತಿ": "makara sankranti",
    "bakrid": "bakrid",
    "ಬಕ್ರೀದ್": "bakrid",
    "republic": "republic day",
    "ಗಣರಾಜ್ಯೋತ್ಸವ": "republic day",
    "independence": "independence day",
    "ಸ್ವಾತಂತ್ರ್ಯ": "independence day",
    "gandhi": "gandhi jayanti",
    "ಗಾಂಧಿ": "gandhi jayanti",
    "muharram": "muharram",
    "milad": "eid-milad",
    "id-ul-fitr": "id-ul-fitr",
    "ramzan": "id-ul-fitr",
}


@lru_cache(maxsize=1)
def _by_year() -> dict[int, tuple[dict, ...]]:
    """Every calendar file, indexed by the year it covers. A bad file is skipped, not fatal."""
    calendars: dict[int, list[dict]] = {}

    for path in sorted(_DATA_DIR.glob(_DATA_PATTERN)):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        # Two shapes: the older flat "events" list, and the state-aware one where the national
        # days and each state sit in their own block. A state block keeps the state's name on
        # every event, so a lookup can be limited to one state.
        blocks: list[tuple[str, object]] = []
        if isinstance(raw, dict):
            if isinstance(raw.get("national"), list):
                blocks.append(("national", raw["national"]))
            states = raw.get("states")
            if isinstance(states, dict):
                blocks.extend((str(name), items) for name, items in states.items())
            if not blocks:
                blocks.append(("", raw.get("events")))

        events = [item for _, items in blocks if isinstance(items, list) for item in items]
        state_of = {
            id(item): name
            for name, items in blocks
            if isinstance(items, list)
            for item in items
        }

        if not events:
            continue

        for item in events:
            if not isinstance(item, dict) or not item.get("date"):
                continue
            if state_of.get(id(item)):
                item = {**item, "state": state_of[id(item)]}

            try:
                year = int(str(item["date"])[:4])
            except ValueError:
                continue

            calendars.setdefault(year, []).append(item)

    return {year: tuple(items) for year, items in calendars.items()}


def covered_years() -> tuple[int, ...]:
    """The years this calendar can answer for, ascending."""
    return tuple(sorted(_by_year()))


def resolve_year(text: str, today: date) -> int:
    """The year a question is about: an explicit one if it names one, else this one."""
    match = _YEAR.search(text or "")

    if match:
        return int(match.group(1))

    return today.year


def _events(year: int | None = None) -> tuple[dict, ...]:
    calendars = _by_year()

    if year is None:
        return tuple(item for items in calendars.values() for item in items)

    return calendars.get(year, ())


def _nearest_year(year: int | None = None) -> int | None:
    """The year to prefer when the caller did not name one.

    "Omit for the nearest" was returning the first match in file order, which is the earliest
    year on disk - so in December 2026 a question about Deepavali answered with 2025-10-22, a date
    more than a year in the past, confidently. The nearest is the current year; if the calendar
    has no file for it, the closest year it does have.
    """
    years = sorted(_by_year())
    if not years:
        return None
    wanted = year or datetime.now(timezone.utc).year
    return min(years, key=lambda value: (abs(value - wanted), value))


def _parse(item: dict) -> tuple[date, dict] | None:
    try:
        return datetime.strptime(str(item["date"]), "%Y-%m-%d").date(), item
    except (ValueError, KeyError):
        return None


def events_on(day: date) -> list[dict]:
    return [item for item in _events(day.year) if item.get("date") == day.isoformat()]


def _one_row_per_day(items: list[dict]) -> list[dict]:
    """The same day from thirty states is one day, not thirty rows.

    ``events_between`` returns every state's own row for a date, which is right for a lookup
    that names a state and wrong for "holidays this week": that answer took the first eight
    rows, so one Karwa Chauth from eight states filled it and the rest of the week was cut
    off. The national block wins a date it covers; a date it does not cover keeps one row,
    a public holiday preferred over a restricted one.
    """

    by_day: dict[str, list[dict]] = {}

    for item in items:
        by_day.setdefault(str(item.get("date")), []).append(item)

    rows: list[dict] = []

    for day in sorted(by_day):
        group = by_day[day]
        national = [item for item in group if str(item.get("state") or "") == "national"]

        if national:
            seen: set[str] = set()

            for item in national:
                key = str(item.get("name_en", "")).casefold()

                if key in seen:
                    continue

                seen.add(key)
                rows.append(item)

            continue

        public = [item for item in group if item.get("is_public_holiday")]

        rows.append((public or group)[0])

    return rows


def events_between(start: date, end: date) -> list[dict]:
    found = []

    for year in range(start.year, end.year + 1):
        for item in _events(year):
            parsed = _parse(item)

            if parsed and start <= parsed[0] <= end:
                found.append(item)

    return sorted(found, key=lambda item: str(item.get("date")))


def _one_row_per_day(items: list[dict]) -> list[dict]:
    """The same day from thirty states is one day, not thirty rows.

    ``events_between`` returns every state's own row for a date, which is right for a lookup
    that names a state and wrong for "holidays this week": that answer took the first eight
    rows, so one Karwa Chauth from eight states filled it and the rest of the week was cut
    off. The national block wins a date it covers (it is the list that holds everywhere); a
    date it does not cover keeps one row, a public holiday preferred over a restricted one.
    """

    by_day: dict[str, list[dict]] = {}

    for item in items:
        by_day.setdefault(str(item.get("date")), []).append(item)

    rows: list[dict] = []

    for day in sorted(by_day):
        group = by_day[day]
        national = [item for item in group if str(item.get("state") or "") == "national"]

        if national:
            seen: set[str] = set()

            for item in national:
                key = str(item.get("name_en", "")).casefold()

                if key in seen:
                    continue

                seen.add(key)
                rows.append(item)

            continue

        public = [item for item in group if item.get("is_public_holiday")]
        rows.append((public or group)[0])

    return rows


def _state_key(value: object) -> str:
    """A state name as one key: "Tamil Nadu", "tamil_nadu" and "tamilnadu" are the same state."""

    return re.sub(r"[\s_-]+", " ", str(value or "")).strip().casefold()


def _in_state(item: dict, state: str) -> bool:
    """A national day belongs to every state; a state's own day only to that state."""

    owner = _state_key(item.get("state"))

    if owner in ("", "national"):
        return True

    # No state asked: the entry is not ruled out, and the answer says which state it is from.
    asked = _state_key(state)

    if not asked:
        return True

    return owner == asked


def _name_parts(item: dict) -> list[str]:
    """Every name the event is known by, one per language, for a query that mentions one."""

    parts = [str(item.get("name_en") or ""), str(item.get("name_kn") or "")]
    names = item.get("names")
    if isinstance(names, dict):
        parts.extend(str(value) for value in names.values())
    return [part for part in parts if len(part) > 2]


def _all_names(item: dict) -> str:
    """Every name the event is known by: English, Kannada and each language in its names map."""

    parts = [str(item.get("name_en") or ""), str(item.get("name_kn") or "")]
    names = item.get("names")
    if isinstance(names, dict):
        parts.extend(str(value) for value in names.values())
    return " ".join(part for part in parts if part)


def find_by_name(query: str, *, year: int | None = None, state: str = "") -> list[dict]:
    """Every event whose name matches, in the year asked about - never a guess.

    The match is word-level, through ``text_match``: an alias the message contains, a name
    the message mentions ("deep" finds Deepavali), or the full name typed inside a sentence.
    It used to be a substring test, which is how "hi" found "Maha Shivaratri".
    """
    text = query.casefold().strip()

    if not text:
        return []

    # "a", "ha", "ka": a fragment is not a name. It matched a word inside a name ("R.A."), and
    # a greeting then came back with a holiday.
    if not any(len(word) >= 3 for word in words(text)):
        return []

    wanted = {target for alias, target in _ALIASES.items() if mentions(text, alias)}
    matches = []

    # Without a year, prefer the nearest one rather than every year on disk in file order.
    scope = _events(year if year is not None else _nearest_year())

    for item in scope:
        name = _all_names(item).casefold()
        key = str(item.get("name_en", "")).casefold()

        hit = any(target and mentions(name, target) for target in wanted)

        if not hit:
            hit = mentions(name, text)

        if not hit:
            # The question names the festival in its own language: Telugu, Hindi, Tamil and so on.
            # A whole word of the question, never a prefix: "holidays" is not "Holi".
            hit = any(part in words(text) for part in _name_parts(item))

        if not hit and key:
            # The name typed as a whole word: "holidays" must not find "Holi" by prefix.
            hit = key in words(text)

        if hit:
            matches.append(item)

    if not matches and year is None:
        # Nothing in the nearest year - a festival that only the other file has. Search them all
        # rather than report it missing.
        for item in _events(None):
            name = _all_names(item).casefold()
            if any(target and mentions(name, target) for target in wanted) or mentions(name, text):
                matches.append(item)

    matches = [item for item in matches if _in_state(item, state)]
    # The same national day sits in the national block and in each state's list, so a question
    # with no state would show it once per state. One row per date and name.
    # A state's own row for a day wins over the national row for the same day, so the answer
    # does not show the same date twice with two slightly different names.
    owned = {
        str(item.get("date"))
        for item in matches
        if str(item.get("state") or "") not in ("", "national")
    }
    matches = [
        item
        for item in matches
        if str(item.get("state") or "") != "national" or str(item.get("date")) not in owned
    ]

    if not str(state or "").strip():
        # No state asked: the same day from a dozen states is one day, not twelve rows.
        one_per_day: dict[str, dict] = {}
        for item in matches:
            one_per_day.setdefault(str(item.get("date")), item)
        matches = list(one_per_day.values())

    seen: set[tuple[str, str]] = set()
    unique = []
    for item in matches:
        key = (str(item.get("date")), str(item.get("name_en", "")).casefold())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return sorted(unique, key=lambda item: str(item.get("date")))


def _describe(item: dict, *, kannada: bool) -> str:
    day = str(item.get("date", ""))
    name = item.get("name_kn") if kannada else item.get("name_en")
    holiday = "ಹೌದು" if item.get("is_public_holiday") else "ಇಲ್ಲ"

    if kannada:
        return f"{name}\nದಿನಾಂಕ: {day}\nಸರ್ಕಾರಿ ರಜೆ: {holiday}"

    line = f"{name}\nDate: {day}\nPublic holiday: {'yes' if item.get('is_public_holiday') else 'no'}"

    if str(item.get("state") or "") == "national":
        line += (
            "\nThis is a central government holiday, the same in every state. "
            "Check the local state calendar once for a state holiday on the same day."
        )

    return line


def _fixed_dates(year: int, *, kannada: bool) -> str:
    """The holidays that cannot move, so they can be stated for any year."""
    lines = []

    for item in _FIXED_NATIONAL:
        day = date(year, item["month"], item["day"]).isoformat()
        name = item["name_kn"] if kannada else item["name_en"]

        if kannada:
            lines.append(f"{name}\nದಿನಾಂಕ: {day}\nಸರ್ಕಾರಿ ರಜೆ: ಹೌದು")
        else:
            lines.append(f"{name}\nDate: {day}\nPublic holiday: yes")

    return "\n\n".join(lines)


def _uncovered_answer(year: int, *, kannada: bool) -> str:
    """What to say for a year with no gazette in the calendar yet.

    It names the year, gives the holidays that cannot move, and says plainly that the rest
    are not published. A plausible-looking festival date for an unpublished year would be
    indistinguishable from a real one.
    """
    if kannada:
        return (
            f"{year} ರ ರಜಾ ಪಟ್ಟಿ ಇನ್ನೂ ಪ್ರಕಟವಾಗಿಲ್ಲ.\n\n"
            "ಸ್ಥಿರ ದಿನಾಂಕದ ರಜೆಗಳು:\n\n" + _fixed_dates(year, kannada=True) + "\n\n"
            "ಉಳಿದ ಹಬ್ಬಗಳ ದಿನಾಂಕಗಳು ಸರ್ಕಾರದ ಗೆಜೆಟ್ ಪ್ರಕಟವಾದ ನಂತರ ಸೇರಿಸಲಾಗುತ್ತದೆ."
        )

    return (
        f"The holiday list for {year} is not published yet, so it is not in this calendar.\n\n"
        "Holidays that cannot move:\n\n"
        + _fixed_dates(year, kannada=False)
        + "\n\nThe festival dates are added once the gazette is out."
    )


def festival_answer(message: str, *, now: datetime | None = None) -> str | None:
    """The answer for a festival or holiday question, or None to let the model handle it.

    None is returned unless the question is clearly about the calendar: a false positive
    here would answer a different question with a date.
    """
    text = (message or "").strip()

    if not text:
        return None

    # "hi", "namaskara", "good morning": conversation, not a question about the calendar.
    # The word-level match below already refuses these; this refuses them one layer earlier,
    # so no future edit to the match can bring the holiday calendar back for a greeting.
    if is_pleasantry(text):
        return None

    # A date question is answered here; a question about the mailbox, the thread or the
    # repository is not, even when it names a festival. Without this, "unread emails about
    # deepavali" was answered with Deepavali's date and the mailbox never looked at.
    if subject_of(text):
        return None

    today = (now or datetime.now(INDIA)).astimezone(INDIA).date()
    # This answer is written in English only. A question in any other script - Kannada, Telugu,
    # Hindi, Tamil and the rest - is left to the model, which answers in the language the user
    # wrote: one language is not treated differently from the others.
    if re.search(r"[\u0900-\u0D7F]", text):
        return None

    kannada = False
    year = resolve_year(text, today)
    covered = year in _by_year()

    asks_when = bool(_WHEN.search(text))
    asks_event = bool(_EVENT_WORD.search(text))
    named = find_by_name(text, year=year) if covered else []

    if named and (asks_when or asks_event or len(text.split()) <= 6):
        lines = [_describe(item, kannada=kannada) for item in named[:4]]
        return "\n\n".join(lines)

    if not covered:
        # Only take the question when it is about the calendar at all.
        if asks_when or asks_event or _YEAR.search(text):
            return _uncovered_answer(year, kannada=kannada)

        return None

    if _TODAY.search(text) and (asks_event or asks_when):
        return _for_days(today, today, kannada=kannada, today=today, empty="ಇಂದು ಯಾವುದೇ ಹಬ್ಬ ಅಥವಾ ರಜೆ ಇಲ್ಲ." if kannada else "No festival or holiday today.")

    if _TOMORROW.search(text) and (asks_event or asks_when):
        day = today + timedelta(days=1)
        return _for_days(day, day, kannada=kannada, today=today, empty="ನಾಳೆ ಯಾವುದೇ ಹಬ್ಬ ಅಥವಾ ರಜೆ ಇಲ್ಲ." if kannada else "No festival or holiday tomorrow.")

    if _WEEK.search(text) and (asks_event or asks_when):
        return _for_days(today, today + timedelta(days=6), kannada=kannada, today=today, empty="ಈ ವಾರ ಯಾವುದೇ ಹಬ್ಬ ಅಥವಾ ರಜೆ ಇಲ್ಲ." if kannada else "No festival or holiday this week.")

    if _MONTH.search(text) and (asks_event or asks_when):
        end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return _for_days(today, end, kannada=kannada, today=today, empty="ಈ ತಿಂಗಳು ಯಾವುದೇ ಹಬ್ಬ ಅಥವಾ ರಜೆ ಇಲ್ಲ." if kannada else "No festival or holiday this month.")

    return None


def _for_days(
    start: date, end: date, *, kannada: bool, empty: str, today: date | None = None
) -> str:
    """A day or a range, headed the way it should be read.

    ``today`` is the date the question was resolved for, not the wall clock. It used to be
    read from ``datetime.now()`` here, so a request that started before midnight - or a
    caller passing ``now=`` - could label a range "Today:" or label today with a date.
    """
    found = _one_row_per_day(events_between(start, end))

    if not found:
        return empty

    reference = today or datetime.now(INDIA).date()

    if kannada:
        head = "ಇಂದು:" if start == end == reference else f"{start.isoformat()} ರಿಂದ {end.isoformat()} ವರೆಗೆ:"
    else:
        head = "Today:" if start == end == reference else f"{start.isoformat()} to {end.isoformat()}:"

    return head + "\n\n" + "\n\n".join(_describe(item, kannada=kannada) for item in found[:8])
