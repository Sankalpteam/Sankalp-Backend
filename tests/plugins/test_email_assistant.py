from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.user.plugins.inbuilt.emails.shared import email_assistant
def test_non_email_chat_is_not_intercepted() -> None:
    import asyncio
    result = asyncio.run(email_assistant.handle_email_chat("user", "conversation", "Explain the moon phases"))
    assert result is None


def test_sender_word_does_not_trigger_send_intent() -> None:
    assert email_assistant._is_send(
        "List my recent Zoho Mail emails and show sender, subject and date"
    ) is False
    assert email_assistant._is_send("Send an email to friend@example.com") is True
    assert email_assistant._is_send("I'm sending an email to friend@example.com") is True

