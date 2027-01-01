"""MCP servers and their tools no longer have a place in the backend database.

The MCP routes are no longer served and the model is no longer offered a person's MCP tools,
so nothing reads or writes these two tables. Dropping them means a future MCP feature cannot
quietly start saving rows again.

Revision ID: 0012_drop_mcp_tables
Revises: 0011_remove_account_rows
Create Date: 2027-01-01
"""
from __future__ import annotations

from alembic import op

revision = "0012_drop_mcp_tables"
down_revision = "0011_remove_account_rows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS mcp_tools")
    op.execute("DROP TABLE IF EXISTS mcp_servers")


def downgrade() -> None:
    # The tables held only rows that were already removed; they are not recreated.
    pass
