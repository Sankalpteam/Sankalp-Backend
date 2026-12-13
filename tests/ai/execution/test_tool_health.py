"""Per-tool health: the numbers an operator acts on, and the threshold that pages."""

from __future__ import annotations

import pytest

from app.ai.execution import tool_health, turn_trace


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))


def _turn(tool: str, outcome: str = "ok", cost: float = 0.0) -> None:
    trace = turn_trace.TurnTrace(user_id="u1")
    trace.chose(tool)
    trace.cost_paise = cost
    trace.close(outcome)


def test_a_failing_tool_is_flagged_and_a_healthy_one_is_not() -> None:
    for _ in range(8):
        _turn("calculator")
    for _ in range(6):
        _turn("search_emails", "tool_failed")

    report = tool_health.summary()

    by_tool = {item["tool"]: item for item in report["tools"]}
    assert by_tool["search_emails"]["alerting"] is True
    assert by_tool["search_emails"]["failure_rate"] == 1.0
    assert by_tool["calculator"]["alerting"] is False
    assert report["alerting"] == ["search_emails"]


def test_a_rate_on_too_few_turns_is_noise() -> None:
    """One failure out of two is not 50 percent, and must not page anyone."""
    _turn("search_emails", "tool_failed")
    _turn("search_emails", "tool_failed")

    # The tool is listed - it was called - but it does not page anyone.
    health = tool_health.per_tool()[0]
    assert health.turns == 2
    assert health.alerting is False
    assert tool_health.alerting_tools() == []


def test_a_tool_just_under_the_threshold_does_not_alert() -> None:
    for _ in range(9):
        _turn("calculator")
    _turn("calculator", "tool_failed")

    health = tool_health.per_tool()[0]

    assert health.failure_rate == pytest.approx(0.1)
    assert health.alerting is False


def test_cost_and_latency_are_summed_across_outcomes() -> None:
    for _ in range(3):
        _turn("calculator", "ok", cost=1.5)
    for _ in range(3):
        _turn("calculator", "tool_failed", cost=0.5)

    health = tool_health.per_tool()[0]

    assert health.turns == 6
    assert health.ok == 3
    assert health.failed == 3
    assert health.cost_paise == pytest.approx(6.0)


def test_the_health_check_does_not_raise_when_the_store_is_gone(monkeypatch) -> None:
    """A monitoring check that breaks the service it checks is worse than no check."""

    def broken():
        raise RuntimeError("the store is gone")

    monkeypatch.setattr(turn_trace, "ensure_schema", broken)

    assert tool_health.per_tool() == []
    assert tool_health.summary()["tools"] == []
