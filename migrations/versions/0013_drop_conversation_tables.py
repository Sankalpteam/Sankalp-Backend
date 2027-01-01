"""Chat no longer has a place in the server's SQLite.

Chat is kept in Firestore. The conversation tables are dropped so nothing can write a
thread, a message or a source row to the server's own database again. API keys and turn
traces stay: they are not chat.

Revision ID: 0013_drop_conversation_tables
Revises: 0012_drop_mcp_tables
Create Date: 2027-01-01
"""
from __future__ import annotations

from alembic import op

revision = "0013_drop_conversation_tables"
down_revision = "0012_drop_mcp_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS message_sources")
    op.execute("DROP TABLE IF EXISTS conversation_shares")
    op.execute("DROP TABLE IF EXISTS messages")
    op.execute("DROP TABLE IF EXISTS conversations")


def downgrade() -> None:
    # The tables held chat that now lives in Firestore; they are not recreated.
    pass
