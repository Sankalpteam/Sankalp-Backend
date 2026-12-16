"""How much of the conversation the model is shown.

Twenty messages, ten exchanges. It was four.

Four was a token decision, and it cost more than it saved: with two exchanges of context the
model could not tell what "that" referred to, could not see the list the user meant by "2", and
could not choose a tool for a request that began three messages ago. A digest was generated on
demand to answer questions about the thread - a second path, built to work around a window that
was too small.

The window applies to the MODEL's payload only.
"""

from __future__ import annotations

# Ten exchanges. Long enough to hold a task the user is in the middle of, short enough that a
# long thread does not re-send its whole self on every message.
DEFAULT_HISTORY_LIMIT = 20


def history_window(
    history: list[tuple[str, str]] | None, limit: int = DEFAULT_HISTORY_LIMIT
) -> list[tuple[str, str]]:
    """The last ``limit`` messages, in order. Never more."""
    if not history:
        return []

    kept = list(history[-max(1, limit):])

    # Start on the user's turn. An odd limit - or a history that does not alternate cleanly - left
    # the window opening with an assistant reply, which is an answer to a question the model can
    # no longer see. One message is dropped rather than sending a reply with no prompt.
    while kept and str(kept[0][0]).strip().lower() != "user":
        kept.pop(0)

    return kept
