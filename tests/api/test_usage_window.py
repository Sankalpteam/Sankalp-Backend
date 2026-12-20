"""The gate and the Usage screen must answer the same question the same way."""

from __future__ import annotations

from app.ai.execution import limits as chat_limits
from app.user import usage as usage_limits


def test_the_gate_and_the_screen_use_the_same_window() -> None:
    """Two answers to one question is how a screen ends up promising something the gate refuses."""
    assert chat_limits._current_window() == usage_limits.window_bounds()[0]


def test_the_gate_and_the_screen_use_the_same_quota() -> None:
    assert usage_limits._quota() == chat_limits.daily_quota()


def test_the_window_is_five_hours_and_does_not_slide() -> None:
    """Anchored to the epoch: two moments in the same window share a key, and the next does not."""
    start = 1_800_000_000

    first, ends = usage_limits.window_bounds(start)
    same, _ = usage_limits.window_bounds(start + 60)
    later, _ = usage_limits.window_bounds(ends + 1)

    assert first == same
    assert later != first
    assert ends - start <= usage_limits.WINDOW_SECONDS
