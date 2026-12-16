"""Per-route authenticated rate-limit overrides.

Revision ID: 0007_rate_limit_overrides
Revises: 0006_endpoints
Create Date: 2026-12-03

Both the legacy service projection and the endpoint records gain nullable
overrides. NULL means the route inherits the gateway's global authenticated
rate limit; the panel only stores, validates and renders the values.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_rate_limit_overrides"
down_revision: Union[str, Sequence[str], None] = "0006_endpoints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("service", sa.Column("rate_limit_rps", sa.Integer(), nullable=True))
    op.add_column("service", sa.Column("rate_limit_burst", sa.Integer(), nullable=True))
    op.add_column("endpoint", sa.Column("rate_limit_rps", sa.Integer(), nullable=True))
    op.add_column("endpoint", sa.Column("rate_limit_burst", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("endpoint") as batch:
        batch.drop_column("rate_limit_burst")
        batch.drop_column("rate_limit_rps")
    with op.batch_alter_table("service") as batch:
        batch.drop_column("rate_limit_burst")
        batch.drop_column("rate_limit_rps")
