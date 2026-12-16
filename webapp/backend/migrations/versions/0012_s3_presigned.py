"""s3 presigned URL flags on services and endpoints

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_s3_presigned"
down_revision = "0011_retired_tunnel_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("service", "endpoint"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column(
                    "s3_presigned",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )
            batch.add_column(
                sa.Column(
                    "s3_presigned_passthrough",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )


def downgrade() -> None:
    for table in ("endpoint", "service"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("s3_presigned_passthrough")
            batch.drop_column("s3_presigned")
