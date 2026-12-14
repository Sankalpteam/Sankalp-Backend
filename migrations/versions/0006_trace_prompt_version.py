"""Add prompt_version to turn_trace, for databases that already ran 0005.

0005 created the table and I added this column to it afterwards. Alembic had already recorded
0005 as applied, so it never ran again: the table kept its old shape, every INSERT naming
prompt_version failed, and the trace wrote nothing at all. Rounds, cost and the prompt version
were all invisible because the row they lived in was never written.

A new revision rather than an edit to an applied one - which is the rule, and the reason this bug
existed.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_trace_prompt_version"
down_revision = "0005_turn_trace"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table):
        return False
    return any(item["name"] == column for item in inspector.get_columns(table))


def upgrade() -> None:
    if not _has_column("turn_trace", "prompt_version"):
        op.add_column(
            "turn_trace",
            sa.Column("prompt_version", sa.String(length=64), nullable=False, server_default=""),
        )


def downgrade() -> None:
    if _has_column("turn_trace", "prompt_version"):
        op.drop_column("turn_trace", "prompt_version")
