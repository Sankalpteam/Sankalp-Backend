"""A message of spaces is an empty message."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.user.chat.chat import ChatRequest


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


def test_blank_items_in_a_list_are_dropped() -> None:
    """The single ids were fixed and the lists were not.

    ["  "] passed, so a file lookup ran for an id that cannot exist and an approval token of spaces
    was compared against every stored one.
    """
    for field in ("file_ids", "approval_tokens"):
        assert getattr(ChatRequest(message="hi", **{field: ["  ", "", "x"]}), field) == ["x"]
        assert getattr(ChatRequest(message="hi", **{field: ["  "]}), field) == []


def test_attachment_fields_of_spaces_are_refused() -> None:
    """Fourth time: a field of spaces is not a value.

    A filename of three spaces shows as an unnamed attachment and a mime_type of spaces is refused
    much later, by a message about the file rather than about the input.
    """
    from app.user.chat.chat import ChatMediaAttachment

    for field in ("filename", "mime_type", "content_base64"):
        with pytest.raises(ValidationError):
            ChatMediaAttachment(**{**{"filename": "f", "mime_type": "m", "content_base64": "AAAA"}, field: "   "})
