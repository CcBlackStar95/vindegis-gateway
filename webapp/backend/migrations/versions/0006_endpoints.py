"""Service endpoints as first-class records.

Revision ID: 0006_endpoints
Revises: 0005_app_subpath
Create Date: 2026-12-03

The endpoint table becomes the source of truth for routes, ports and tunnel
enablement. Every existing service is copied into a single endpoint named
"default"; the legacy service columns are intentionally kept and remain a
synchronized projection of that default endpoint.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_endpoints"
down_revision: Union[str, Sequence[str], None] = "0005_app_subpath"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "endpoint",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "service_id",
            sa.Integer(),
            sa.ForeignKey("service.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("internal_port", sa.Integer(), nullable=False),
        sa.Column("tunnel_enabled", sa.Boolean(), nullable=False),
        sa.Column("tunnel_name", sa.String(length=63), nullable=True),
        sa.Column("prefix", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("upstream", sa.String(length=500), nullable=True),
        sa.Column("ws_upstream", sa.String(length=500), nullable=True),
        sa.Column("strip_prefix", sa.Boolean(), nullable=False),
        sa.Column("app_subpath", sa.Boolean(), nullable=False),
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
        sa.UniqueConstraint("service_id", "name", name="uq_endpoint_service_name"),
    )
    op.create_index("ix_endpoint_service_id", "endpoint", ["service_id"])
    op.create_index("ix_endpoint_prefix", "endpoint", ["prefix"], unique=True)
    op.create_index("ix_endpoint_tunnel_name", "endpoint", ["tunnel_name"], unique=True)
    op.create_index("ix_endpoint_kind", "endpoint", ["kind"])

    connection = op.get_bind()
    connection.execute(
        sa.text(
            """
            INSERT INTO endpoint (
                service_id, name, internal_port, tunnel_enabled, tunnel_name,
                prefix, kind, upstream, ws_upstream, strip_prefix, app_subpath,
                login, profile, roles, write_roles, allow_all_authenticated,
                s3_endpoint, s3_bucket, s3_signing, s3_region,
                s3_access_key_env, s3_secret_key_env
            )
            SELECT
                id, 'default', internal_port, tunnel_enabled,
                CASE WHEN tunnel_enabled THEN slug ELSE NULL END,
                prefix, kind, upstream, ws_upstream, strip_prefix, app_subpath,
                login, profile, roles, write_roles, allow_all_authenticated,
                s3_endpoint, s3_bucket, s3_signing, s3_region,
                s3_access_key_env, s3_secret_key_env
            FROM service
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_endpoint_kind", table_name="endpoint")
    op.drop_index("ix_endpoint_tunnel_name", table_name="endpoint")
    op.drop_index("ix_endpoint_prefix", table_name="endpoint")
    op.drop_index("ix_endpoint_service_id", table_name="endpoint")
    op.drop_table("endpoint")
