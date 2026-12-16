"""One row per chat turn: what the model was offered, what it chose, and how it went.

Revision ID: 0005_turn_trace
Revises: 0004_chat_turn_claims

Without this there is nothing to measure. A tool-selection eval needs real questions, an
alert needs a failure rate, and a cost review needs tokens per turn - and none of the three
can be built from logs that are written only when something goes wrong.

The row holds no prompt text and no tool output: a turn id, the counts, the tool names, the
outcome and the timings. The message itself is not stored here.
"""
from __future__ import annotations

from alembic import op

revision = "0005_turn_trace"
down_revision = "0004_chat_turn_claims"
branch_labels = None
depends_on = None


def _auto_id() -> str:
    """An auto-incrementing primary key, in the dialect being migrated.

    AUTOINCREMENT is SQLite's word. Postgres rejects the whole statement on it, so this migration
    could never run against Postgres at all - which the postgres-store job has been reporting on
    every commit while the SQLite run stayed green. One schema, two dialects, one column definition
    that has to be written twice.
    """
    name = op.get_bind().dialect.name

    if name == "postgresql":
        return "BIGSERIAL PRIMARY KEY"

    return "INTEGER PRIMARY KEY AUTOINCREMENT"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS turn_trace (
            id {_auto_id()},
            turn_key TEXT NOT NULL,
            user_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL DEFAULT '',
            surface TEXT NOT NULL DEFAULT 'api'
                CHECK(surface IN ('api', 'stream', 'channel', 'voice')),
            tools_offered INTEGER NOT NULL DEFAULT 0,
            tool_chosen TEXT NOT NULL DEFAULT '',
            tool_calls INTEGER NOT NULL DEFAULT 0,
            outcome TEXT NOT NULL DEFAULT 'no_tool'
                CHECK(outcome IN ('ok', 'no_tool', 'tool_failed', 'model_failed', 'refused')),
            reason TEXT NOT NULL DEFAULT '',
            rounds INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cost_paise REAL NOT NULL DEFAULT 0,
            prompt_version TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_turn_trace_created ON turn_trace(created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_turn_trace_tool ON turn_trace(tool_chosen, outcome)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_turn_trace_user ON turn_trace(user_id, created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_turn_trace_user")
    op.execute("DROP INDEX IF EXISTS idx_turn_trace_tool")
    op.execute("DROP INDEX IF EXISTS idx_turn_trace_created")
    op.execute("DROP TABLE IF EXISTS turn_trace")
