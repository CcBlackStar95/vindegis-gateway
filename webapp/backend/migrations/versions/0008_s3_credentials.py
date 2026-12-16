"""s3 signing credentials stored encrypted on the service/endpoint

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_s3_credentials"
down_revision = "0007_rate_limit_overrides"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("service", "endpoint"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("s3_access_key_enc", sa.Text(), nullable=True))
            batch.add_column(sa.Column("s3_secret_key_enc", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in ("endpoint", "service"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("s3_secret_key_enc")
            batch.drop_column("s3_access_key_enc")
