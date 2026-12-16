"""API keys, which the developer console has been calling for since it was written.

The console's keys screen calls GET /v1/keys, POST /v1/keys and POST /v1/keys/revoke. None of them
existed - there was no route and no table - so the screen that manages every developer's credentials
answered 404 on all three.

Only a hash is stored. The key itself is shown once, at creation, and never again: a table of live
credentials is a table that leaks them.

Times are unix seconds, because that is what the console reads (`createdAt`, `lastUsedAt`) and what
the rest of this database already uses.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0007_api_keys"
down_revision = "0006_trace_prompt_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            prefix TEXT NOT NULL,
            key_hash TEXT NOT NULL UNIQUE,
            env TEXT NOT NULL DEFAULT 'live',
            revoked INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL,
            last_used_at INTEGER
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS api_keys_user_idx ON api_keys (user_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS api_keys_user_idx")
    op.execute("DROP TABLE IF EXISTS api_keys")
