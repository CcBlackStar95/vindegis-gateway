"""Advanced compose YAML for a service.

Revision ID: 0003_advanced_yaml
Revises: 0002_services
Create Date: 2026-11-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_advanced_yaml"
down_revision: Union[str, Sequence[str], None] = "0002_services"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("service", sa.Column("advanced_yaml", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("service") as batch:
        batch.drop_column("advanced_yaml")
