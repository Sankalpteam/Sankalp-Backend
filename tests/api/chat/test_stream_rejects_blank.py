"""The streaming endpoint must reject a blank message at the edge, not inside the gateway."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.user.chat.platform import MemoryCandidatesRequest, StreamChatRequest


def test_a_message_of_spaces_is_refused_by_both_models() -> None:
    """min_length counts characters, so three spaces passed.

    It reached the gateway, which raised ValueError("message cannot be empty") out of the handler -
    a 500 on the streaming endpoint for something the non-streaming endpoint answers with 422. The
    same fix went into ChatRequest and was not swept to here.
    """
    for model in (StreamChatRequest, MemoryCandidatesRequest):
        with pytest.raises(ValidationError):
            model(message="   ")


def test_a_real_message_is_trimmed() -> None:
    assert StreamChatRequest(message="  hi  ").message == "hi"
