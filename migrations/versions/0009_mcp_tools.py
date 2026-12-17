"""Remember what each MCP server said it can do.

The tools are fetched on demand, but the last answer is kept so the chat screen can show what a server
offers without calling it on every page load. It is a cache, not the source of truth: a refresh asks
the server again.
"""
from __future__ import annotations

from alembic import op

revision = "0009_mcp_tools"
down_revision = "0008_mcp_servers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE mcp_servers ADD COLUMN tools_json TEXT NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE mcp_servers ADD COLUMN tools_synced_at INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE mcp_servers DROP COLUMN tools_synced_at")
    op.execute("ALTER TABLE mcp_servers DROP COLUMN tools_json")
