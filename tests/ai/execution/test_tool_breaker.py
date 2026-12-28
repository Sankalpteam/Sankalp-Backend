"""A failing tool is retried once with the reason, then skipped."""

from __future__ import annotations

import pytest

from app.ai.execution import tool_breaker


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")
    tool_breaker.reset()
    yield
    tool_breaker.reset()


def test_a_tool_opens_after_consecutive_failures() -> None:
    for _ in range(tool_breaker.BREAKER_THRESHOLD):
        assert tool_breaker.is_open("u1", "search_emails") is False
        tool_breaker.record_failure("u1", "search_emails")

    assert tool_breaker.is_open("u1", "search_emails") is True


def test_a_success_closes_it() -> None:
    for _ in range(tool_breaker.BREAKER_THRESHOLD):
        tool_breaker.record_failure("u1", "search_emails")
    assert tool_breaker.is_open("u1", "search_emails") is True

    tool_breaker.record_success("u1", "search_emails")

    assert tool_breaker.is_open("u1", "search_emails") is False


def test_it_closes_itself_after_the_cooldown() -> None:
    """A connector that recovered must be usable again without a restart."""
    now = 1000.0
    for _ in range(tool_breaker.BREAKER_THRESHOLD):
        tool_breaker.record_failure("u1", "search_emails", now=now)
    assert tool_breaker.is_open("u1", "search_emails", now=now) is True

    later = now + tool_breaker.BREAKER_COOLDOWN_SECONDS + 1
    assert tool_breaker.is_open("u1", "search_emails", now=later) is False


def test_one_users_failure_does_not_skip_another_users_tool() -> None:
    for _ in range(tool_breaker.BREAKER_THRESHOLD):
        tool_breaker.record_failure("u1", "search_emails")

    assert tool_breaker.is_open("u2", "search_emails") is False


def test_a_turn_stops_after_two_failures_of_the_same_tool() -> None:
    """A third attempt is a loop, not a recovery."""
    attempts = tool_breaker.TurnAttempts()

    assert attempts.exhausted("search_emails") is False
    attempts.failed("search_emails")
    assert attempts.exhausted("search_emails") is False
    attempts.failed("search_emails")
    assert attempts.exhausted("search_emails") is True


def test_the_hint_asks_for_a_different_next_step() -> None:
    """Handing back the raw error let the model repeat the same call."""
    hint = tool_breaker.retry_hint("search_emails", "no email account is connected")

    # The handler name reached the model, and the model repeats what it is told, so a user read
    # "search_emails did not succeed" mid-reply. It says Email.
    assert "search_emails" not in hint
    assert "Email" in hint
    assert "no email account is connected" in hint
    assert "Do not call it again" in hint


@pytest.mark.asyncio
async def test_the_loop_skips_a_tool_that_is_known_to_be_down(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution.tool_loop import run_tool_loop

    for _ in range(tool_breaker.BREAKER_THRESHOLD):
        tool_breaker.record_failure("u1", "search_emails")

    codes: list[str] = []

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, **kwargs):
        result = await execute_tool("search_emails", {"query": "x"})
        codes.append(str(result.get("code") or "ok"))
        return "I could not check your mail right now."

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "check my email", history=[])

    assert codes == ["TOOL_SKIPPED"]


def test_no_message_puts_a_handler_name_in_front_of_the_user() -> None:
    """Two of the three did. The skip message was fixed and the retry hint was not."""
    import re

    for tool in ("read_email", "search_emails", "github_list_branches",
                 "prepare_email_to_send", "instagram_get_profile", "code_analysis"):
        for text in (tool_breaker.skip_message(tool), tool_breaker.retry_hint(tool, "boom")):
            assert not re.search(r"\b[a-z]+_[a-z_]+\b", text.split(":")[0]), text
