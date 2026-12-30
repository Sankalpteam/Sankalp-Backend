"""Account context: connected accounts and stale refusal cleanup.

The model should know what the user has connected, and old refusals should be
dropped so the model reasons from current state.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import account_context


def test_connected_accounts_returns_empty_when_none() -> None:
    assert account_context.connected_accounts("") == []


def test_accounts_instruction_is_empty_when_nothing_connected() -> None:
    assert account_context.accounts_instruction("u1") == ""


def test_without_stale_refusals_drops_assistant_refusals(monkeypatch) -> None:
    # Only when something is connected: with nothing connected the refusal was accurate.
    monkeypatch.setattr(account_context, "connected_accounts", lambda user_id: ["github"])
    history = [("user", "check github"), ("assistant", "I don't have access")]
    result = account_context.without_stale_refusals(history, "u1")
    assert result == [("user", "check github")]


def test_without_stale_refusals_keeps_the_refusal_when_nothing_is_connected() -> None:
    history = [("user", "check github"), ("assistant", "I don't have access")]
    result = account_context.without_stale_refusals(history, "u1")
    assert result == history
