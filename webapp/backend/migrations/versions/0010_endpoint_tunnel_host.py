"""optional host target for unmanaged tunnel endpoints

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_endpoint_tunnel_host"
down_revision = "0009_s3_virtual_host"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("endpoint") as batch:
        batch.add_column(sa.Column("tunnel_host", sa.String(length=253), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("endpoint") as batch:
        batch.drop_column("tunnel_host")
