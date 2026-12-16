"""A message of spaces is an empty message."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.chat.chat import ChatRequest


def test_a_message_of_spaces_is_refused() -> None:
    """min_length counts characters, so three spaces passed.

    An empty prompt reached the model, cost a call, and came back as a confused answer. The tools
    reject a required string of spaces; the request never did.
    """
    for message in ("", "   ", "\n\t "):
        with pytest.raises(ValidationError):
            ChatRequest(message=message)


def test_a_real_message_is_trimmed_not_refused() -> None:
    assert ChatRequest(message="  hi  ").message == "hi"


def test_an_id_of_spaces_is_not_an_id() -> None:
    """The message was fixed and these were not.

    "   " passed min_length, so a lookup ran against a conversation that cannot exist and the user
    got a not-found for something they never typed.
    """
    for field in ("conversation_id", "file_id"):
        with pytest.raises(ValidationError):
            ChatRequest(message="hi", **{field: "   "})

        assert getattr(ChatRequest(message="hi", **{field: "  x  "}), field) == "x"
