"""Keep the sources an answer used with that message.

The web keeps them in its own store and Firestore, but the conversation table had no place
for them, so a reload from the server lost the list under every earlier answer.

Revision ID: 0010_message_sources
Revises: 0009_mcp_tools
Create Date: 2026-12-31
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_message_sources"
down_revision = "0009_mcp_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    if "sources" in sa.inspect(bind).get_columns("messages"):
        return

    # JSON text, one list per message: [{title, url}]. Empty for a message without sources.
    op.add_column("messages", sa.Column("sources", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()

    if "sources" not in [column["name"] for column in sa.inspect(bind).get_columns("messages")]:
        return

    op.drop_column("messages", "sources")
