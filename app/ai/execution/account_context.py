from __future__ import annotations

from typing import Any

from app.db import get_session
from app.models import ConnectedAccount


def connected_accounts(user_id: str) -> list[ConnectedAccount]:
    session = get_session()
    try:
        return session.query(ConnectedAccount).filter_by(user_id=user_id).all()
    finally:
        session.close()


def accounts_instruction(user_id: str) -> str:
    accounts = connected_accounts(user_id)
    if not accounts:
        return ""
    lines = [f"Connected: {a.service} ({a.provider})" for a in accounts]
    return "\n".join(lines)


def without_stale_refusals(history: list[tuple[str, str]], user_id: str) -> list[tuple[str, str]]:
    if not history:
        return []
    result: list[tuple[str, str]] = []
    for speaker, text in history:
        if speaker == "assistant" and "I don't have access" in text:
            continue
        result.append((speaker, text))
    return result
