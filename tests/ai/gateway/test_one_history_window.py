"""Both providers see the same conversation."""

from __future__ import annotations

from app.ai.execution.history_window import DEFAULT_HISTORY_LIMIT, history_window
from app.ai.gateway.sarvam_service import _messages


def _history(count: int) -> list[tuple[str, str]]:
    return [("user" if index % 2 == 0 else "assistant", f"m{index}") for index in range(count)]


def test_sarvam_keeps_the_same_number_of_messages_as_gemini() -> None:
    """It kept six; Gemini keeps twenty.

    So a conversation that fell back to Sarvam silently lost fourteen messages of context, and the
    same question got a different answer depending on which provider happened to serve it.
    """
    history = _history(40)
    expected = len(history_window(history))

    built = _messages("hi", history, "", "")
    kept = len(built) - 2  # the system message and the prompt

    assert kept == expected == DEFAULT_HISTORY_LIMIT


def test_the_oldest_messages_are_the_ones_dropped() -> None:
    built = _messages("hi", _history(40), "", "")

    assert built[1]["content"] == f"m{40 - DEFAULT_HISTORY_LIMIT}"
