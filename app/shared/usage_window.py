"""The five-hour usage window, and nothing else.

This lived in app/api/usage_limits.py, and app/ai/execution/limits.py imported it from there - a core
module reaching up into the API layer, which is backwards. The window is arithmetic over a timestamp;
it belongs to neither the user's screen nor the console's.

Anchored to the epoch rather than to the first message: a window that starts when you do would never
let two people compare, and would slide every time someone wrote.
"""
from __future__ import annotations

import time

WINDOW_SECONDS = 5 * 60 * 60


def window_bounds(now: float | None = None) -> tuple[str, int]:
    """The key for this five-hour window, and the unix second it ends."""
    stamp = int(now if now is not None else time.time())
    index = stamp // WINDOW_SECONDS
    ends = (index + 1) * WINDOW_SECONDS
    return f"w{index}", ends
