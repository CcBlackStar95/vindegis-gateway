"""Initial audit table.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("actor_sub", sa.String(), nullable=False),
        sa.Column("actor_email", sa.String(), nullable=True),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("target_type", sa.String(), nullable=True),
        sa.Column("target_id", sa.String(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("result", sa.String(), nullable=False),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_actor_sub", "audit", ["actor_sub"])
    op.create_index("ix_audit_actor_email", "audit", ["actor_email"])
    op.create_index("ix_audit_action", "audit", ["action"])
    op.create_index("ix_audit_target_type", "audit", ["target_type"])
    op.create_index("ix_audit_target_id", "audit", ["target_id"])
    op.create_index("ix_audit_result", "audit", ["result"])
    op.create_index("ix_audit_created_at", "audit", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_created_at", table_name="audit")
    op.drop_index("ix_audit_result", table_name="audit")
    op.drop_index("ix_audit_target_id", table_name="audit")
    op.drop_index("ix_audit_target_type", table_name="audit")
    op.drop_index("ix_audit_action", table_name="audit")
    op.drop_index("ix_audit_actor_email", table_name="audit")
    op.drop_index("ix_audit_actor_sub", table_name="audit")
    op.drop_table("audit")
