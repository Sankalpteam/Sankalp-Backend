"""MCP servers a person adds themselves.

A server is a name, an endpoint and an optional token. Its tools are not stored: they are asked for
when they are needed, which is the whole point of MCP over shipping a catalogue with every message.

The token is encrypted with the same key the integration tokens use, not stored in clear.
"""
from __future__ import annotations

from alembic import op

revision = "0008_mcp_servers"
down_revision = "0007_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS mcp_servers (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            token_encrypted BLOB,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL,
            last_seen_at INTEGER,
            last_error TEXT NOT NULL DEFAULT ''
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS mcp_servers_user_idx ON mcp_servers (user_id, created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS mcp_servers_user_idx")
    op.execute("DROP TABLE IF EXISTS mcp_servers")
