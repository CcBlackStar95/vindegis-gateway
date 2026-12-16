"""Services, routes and encrypted environment variables.

Revision ID: 0002_services
Revises: 0001_initial
Create Date: 2026-11-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_services"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "service",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("slug", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image", sa.String(length=512), nullable=False),
        sa.Column("internal_port", sa.Integer(), nullable=False),
        sa.Column("volumes", sa.Text(), nullable=False),
        sa.Column("command", sa.Text(), nullable=True),
        sa.Column("healthcheck", sa.Text(), nullable=True),
        sa.Column("restart_policy", sa.String(length=40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("prefix", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("upstream", sa.String(length=500), nullable=True),
        sa.Column("ws_upstream", sa.String(length=500), nullable=True),
        sa.Column("strip_prefix", sa.Boolean(), nullable=False),
        sa.Column("login", sa.Boolean(), nullable=False),
        sa.Column("profile", sa.String(length=16), nullable=True),
        sa.Column("roles", sa.Text(), nullable=False),
        sa.Column("write_roles", sa.Text(), nullable=False),
        sa.Column("allow_all_authenticated", sa.Boolean(), nullable=False),
        sa.Column("s3_endpoint", sa.String(length=500), nullable=True),
        sa.Column("s3_bucket", sa.String(length=255), nullable=True),
        sa.Column("s3_signing", sa.Boolean(), nullable=False),
        sa.Column("s3_region", sa.String(length=64), nullable=True),
        sa.Column("s3_access_key_env", sa.String(length=128), nullable=True),
        sa.Column("s3_secret_key_env", sa.String(length=128), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_service_slug", "service", ["slug"], unique=True)
    op.create_index("ix_service_prefix", "service", ["prefix"], unique=True)
    op.create_index("ix_service_kind", "service", ["kind"])
    op.create_index("ix_service_created_at", "service", ["created_at"])
    op.create_index("ix_service_updated_at", "service", ["updated_at"])

    op.create_table(
        "env_var",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "service_id",
            sa.Integer(),
            sa.ForeignKey("service.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value_encrypted", sa.Text(), nullable=False),
        sa.Column("is_secret", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("service_id", "key", name="uq_env_var_service_key"),
    )
    op.create_index("ix_env_var_service_id", "env_var", ["service_id"])


def downgrade() -> None:
    op.drop_index("ix_env_var_service_id", table_name="env_var")
    op.drop_table("env_var")
    op.drop_index("ix_service_updated_at", table_name="service")
    op.drop_index("ix_service_created_at", table_name="service")
    op.drop_index("ix_service_kind", table_name="service")
    op.drop_index("ix_service_prefix", table_name="service")
    op.drop_index("ix_service_slug", table_name="service")
    op.drop_table("service")
