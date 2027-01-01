"""Remove account-related rows that no longer belong in backend SQLite.

Account details now come from Indo Account on demand. MCP server rows are removed as part
of the same cleanup. Chat history is written to Firestore when the service account is set.

Revision ID: 0011_remove_account_rows
Revises: 0010_message_sources
Create Date: 2027-01-01
"""
from __future__ import annotations

from alembic import op

revision = "0011_remove_account_rows"
down_revision = "0010_message_sources"
branch_labels = None
depends_on = None

_PROFILE_KEYS = ("name", "nickname", "profession", "email", "full_name", "mobile", "default_language")


def upgrade() -> None:
    op.execute("DELETE FROM mcp_servers")
    op.execute(
        "DELETE FROM memories WHERE key IN ("
        + ", ".join(f"'{key}'" for key in _PROFILE_KEYS)
        + ")"
    )


def downgrade() -> None:
    # Deleted rows cannot be restored.
    pass
