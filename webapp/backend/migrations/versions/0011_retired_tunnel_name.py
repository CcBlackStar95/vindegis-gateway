"""tombstone freed tunnel map keys

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_retired_tunnel_name"
down_revision = "0010_endpoint_tunnel_host"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "retired_tunnel_name",
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("retired_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )
    op.create_index(
        "ix_retired_tunnel_name_service_id",
        "retired_tunnel_name",
        ["service_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_retired_tunnel_name_service_id", table_name="retired_tunnel_name")
    op.drop_table("retired_tunnel_name")
