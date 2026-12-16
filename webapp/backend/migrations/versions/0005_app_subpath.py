"""App subpath routing option for a service.

Revision ID: 0005_app_subpath
Revises: 0004_tunnel_enabled
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_app_subpath"
down_revision: Union[str, Sequence[str], None] = "0004_tunnel_enabled"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "service",
        sa.Column(
            "app_subpath",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("service") as batch:
        batch.drop_column("app_subpath")
