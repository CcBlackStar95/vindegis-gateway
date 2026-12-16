"""Tunnel enablement for a service.

Revision ID: 0004_tunnel_enabled
Revises: 0003_advanced_yaml
Create Date: 2026-12-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_tunnel_enabled"
down_revision: Union[str, Sequence[str], None] = "0003_advanced_yaml"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "service",
        sa.Column(
            "tunnel_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("service") as batch:
        batch.drop_column("tunnel_enabled")
