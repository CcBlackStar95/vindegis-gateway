from datetime import datetime, timezone

from sqlalchemy import Column, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Audit(SQLModel, table=True):
    """Append-only record of mutations and security decisions."""

    __tablename__ = "audit"

    id: int | None = Field(default=None, primary_key=True)
    actor_sub: str = Field(index=True)
    actor_email: str | None = Field(default=None, index=True)
    action: str = Field(index=True)
    target_type: str | None = Field(default=None, index=True)
    target_id: str | None = Field(default=None, index=True)
    summary: str = Field(default="{}", sa_column=Column(Text, nullable=False))
    result: str = Field(default="ok", index=True)
    error: str | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True)


class Service(SQLModel, table=True):
    """A managed container and the gateway route that exposes it."""

    __tablename__ = "service"

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(sa_column=Column(String(40), unique=True, index=True, nullable=False))
    name: str = Field(sa_column=Column(String(120), nullable=False))
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))

    image: str = Field(sa_column=Column(String(512), nullable=False))
    internal_port: int = Field(default=8080)
    volumes: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    command: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    healthcheck: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    advanced_yaml: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    restart_policy: str = Field(default="unless-stopped", max_length=40)
    enabled: bool = Field(default=True)
    tunnel_enabled: bool = Field(default=False)

    prefix: str = Field(sa_column=Column(String(200), unique=True, index=True, nullable=False))
    kind: str = Field(default="http", max_length=16, index=True)
    upstream: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    ws_upstream: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    strip_prefix: bool = Field(default=False)
    app_subpath: bool = Field(default=False)
    login: bool = Field(default=False)
    profile: str | None = Field(default=None, max_length=16)
    roles: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    write_roles: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    allow_all_authenticated: bool = Field(default=False)
    rate_limit_rps: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    rate_limit_burst: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))

    s3_endpoint: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    s3_bucket: str | None = Field(default=None, sa_column=Column(String(255), nullable=True))
    s3_signing: bool = Field(default=False)
    s3_virtual_host: bool = Field(default=False)
    s3_presigned: bool = Field(default=False)
    s3_presigned_passthrough: bool = Field(default=False)
    s3_region: str | None = Field(default=None, max_length=64)
    s3_access_key_env: str | None = Field(default=None, max_length=128)
    s3_secret_key_env: str | None = Field(default=None, max_length=128)
    s3_access_key_enc: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    s3_secret_key_enc: str | None = Field(default=None, sa_column=Column(Text, nullable=True))

    version: int = Field(default=1)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    updated_at: datetime = Field(default_factory=utcnow, index=True)

    endpoints: list["Endpoint"] = Relationship(
        back_populates="service",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class Endpoint(SQLModel, table=True):
    """A port and route exposed by a service container.

    The default endpoint (``name == "default"``) is mirrored onto the legacy
    ``Service`` route columns so older code and rollbacks keep working.
    """

    __tablename__ = "endpoint"
    __table_args__ = (
        UniqueConstraint("service_id", "name", name="uq_endpoint_service_name"),
    )

    id: int | None = Field(default=None, primary_key=True)
    service_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("service.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(sa_column=Column(String(32), nullable=False))
    internal_port: int = Field(default=8080)
    tunnel_enabled: bool = Field(default=False)
    tunnel_name: str | None = Field(
        default=None,
        sa_column=Column(String(63), nullable=True, unique=True, index=True),
    )
    tunnel_host: str | None = Field(
        default=None,
        sa_column=Column(String(253), nullable=True),
    )

    prefix: str = Field(sa_column=Column(String(200), unique=True, index=True, nullable=False))
    kind: str = Field(default="http", max_length=16, index=True)
    upstream: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    ws_upstream: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    strip_prefix: bool = Field(default=False)
    app_subpath: bool = Field(default=False)
    login: bool = Field(default=False)
    profile: str | None = Field(default=None, max_length=16)
    roles: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    write_roles: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    allow_all_authenticated: bool = Field(default=False)
    rate_limit_rps: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    rate_limit_burst: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))

    s3_endpoint: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    s3_bucket: str | None = Field(default=None, sa_column=Column(String(255), nullable=True))
    s3_signing: bool = Field(default=False)
    s3_virtual_host: bool = Field(default=False)
    s3_presigned: bool = Field(default=False)
    s3_presigned_passthrough: bool = Field(default=False)
    s3_region: str | None = Field(default=None, max_length=64)
    s3_access_key_env: str | None = Field(default=None, max_length=128)
    s3_secret_key_env: str | None = Field(default=None, max_length=128)
    s3_access_key_enc: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    s3_secret_key_enc: str | None = Field(default=None, sa_column=Column(Text, nullable=True))

    service: "Service" = Relationship(back_populates="endpoints")


class EnvVar(SQLModel, table=True):
    """Service environment variables; values are encrypted at rest."""

    __tablename__ = "env_var"
    __table_args__ = (UniqueConstraint("service_id", "key", name="uq_env_var_service_key"),)

    id: int | None = Field(default=None, primary_key=True)
    service_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("service.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    key: str = Field(sa_column=Column(String(128), nullable=False))
    value_encrypted: str = Field(sa_column=Column(Text, nullable=False))
    is_secret: bool = Field(default=False)
    updated_at: datetime = Field(default_factory=utcnow)


class RetiredTunnelName(SQLModel, table=True):
    """A tunnel map key that must not be bound to a different service again.

    Tunnel roles are derived from the map/path key, so reusing a freed name for
    a different service would let a user holding the old role reach the new
    target. Retiring the name keeps the role bound to the same service; the same
    service may re-enable its own name.
    """

    __tablename__ = "retired_tunnel_name"

    name: str = Field(primary_key=True, max_length=63)
    service_id: int = Field(index=True)
    retired_at: datetime = Field(default_factory=utcnow)
