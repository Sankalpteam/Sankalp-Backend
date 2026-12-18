"""Whether this account may talk to GitHub at all.

The tool declarations are built from this, so a disconnected account is offered no GitHub tool rather
than being offered eighteen that all refuse.
"""

from __future__ import annotations

from app.capabilities.connectors.store import get_integration_token


def is_connected(user_id: str) -> bool:
    user = (user_id or "").strip()
    if not user:
        return False
    row = get_integration_token(user, "github")
    return row is not None and bool(str(getattr(row, "access_token", "") or "").strip())
