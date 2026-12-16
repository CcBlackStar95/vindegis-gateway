"""s3 virtual-hosted addressing flag on services and endpoints

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_s3_virtual_host"
down_revision = "0008_s3_credentials"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("service", "endpoint"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column(
                    "s3_virtual_host",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )


def downgrade() -> None:
    for table in ("endpoint", "service"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("s3_virtual_host")
