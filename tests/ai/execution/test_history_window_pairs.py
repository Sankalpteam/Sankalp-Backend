"""The window must open on a question, not on an answer to one nobody can see."""

from __future__ import annotations

from app.ai.execution.history_window import history_window


def _alternating(count: int) -> list[tuple[str, str]]:
    return [("user" if index % 2 == 0 else "assistant", f"m{index}") for index in range(count)]


def test_the_window_opens_on_a_user_turn() -> None:
    """An odd limit left the window opening with an assistant reply.

    That is an answer to a question the model can no longer see.
    """
    for limit in (20, 5, 3, 2, 1):
        kept = history_window(_alternating(30), limit=limit)
        if kept:
            assert kept[0][0] == "user", (limit, kept[0])


def test_an_even_limit_is_unchanged() -> None:
    kept = history_window(_alternating(30), limit=20)

    assert len(kept) == 20
    assert kept[0] == ("user", "m10")
    assert kept[-1] == ("assistant", "m29")


def test_a_history_that_does_not_alternate_is_trimmed_not_crashing() -> None:
    history = [("assistant", "a"), ("assistant", "b"), ("user", "c"), ("assistant", "d")]

    kept = history_window(history, limit=4)

    assert kept[0] == ("user", "c")
