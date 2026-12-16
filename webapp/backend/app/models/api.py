from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class IdentityOut(BaseModel):
    sub: str
    username: str | None = None
    email: str | None = None
    name: str | None = None
    roles: list[str] = Field(default_factory=list)
    dev: bool = False


class AuditOut(BaseModel):
    id: int
    actor_sub: str
    actor_email: str | None = None
    action: str
    target_type: str | None = None
    target_id: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    result: Literal["ok", "error"]
    error: str | None = None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditOut]
    total: int
    limit: int
    offset: int


class ComponentHealth(BaseModel):
    status: Literal["ok", "error", "unknown"]
    detail: str | None = None


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    database: ComponentHealth
    gateway: ComponentHealth


class SettingsOut(BaseModel):
    app_name: str
    environment: str
    version: str
    base_path: str
    service_root: str
    service_network: str
    gateway_container: str
    gateway_routes_path: str
    tunnel_map_path: str
    gateway_timeout_seconds: int
    compose_timeout_seconds: int
    docker_binary: str
    keycloak_issuer: str
    keycloak_realm: str
    keycloak_client_id: str
    keycloak_admin_configured: bool
    secret_key_configured: bool
    panel_roles: dict[str, str]
    auth_configured: bool


class ConfigOut(BaseModel):
    public_gateway_url: str = ""
    base_path: str = "/"


class KeycloakUserOut(BaseModel):
    id: str
    username: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    enabled: bool


class KeycloakUserCreate(BaseModel):
    username: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    enabled: bool = True
    temporary_password: str | None = None
    roles: list[str] = Field(default_factory=list)


class KeycloakUserUpdate(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    enabled: bool | None = None


class KeycloakUserActionsEmail(BaseModel):
    actions: list[str] = Field(default_factory=lambda: ["UPDATE_PASSWORD"])


class KeycloakSyncOut(BaseModel):
    synced: list[dict] = Field(default_factory=list)
    message: str = ""


class ServiceRoleOut(BaseModel):
    service_id: int
    slug: str
    name: str
    read_role: str
    write_role: str
    tunnel_role: str
    tunnel_roles: list[str] = Field(default_factory=list)


class KeycloakGroupOut(BaseModel):
    id: str
    name: str
    path: str | None = None
    member_count: int = 0
    service_roles: list[str] = Field(default_factory=list)


class KeycloakGroupDetailOut(KeycloakGroupOut):
    members: list[KeycloakUserOut] = Field(default_factory=list)
    available_services: list[ServiceRoleOut] = Field(default_factory=list)


class KeycloakGroupCreate(BaseModel):
    name: str
    roles: list[str] = Field(default_factory=list)


class KeycloakGroupRolesUpdate(BaseModel):
    roles: list[str] = Field(default_factory=list)


class KeycloakGroupMemberAdd(BaseModel):
    user_id: str


class UserRolesOut(BaseModel):
    user_id: str
    service_roles: list[str] = Field(default_factory=list)
    panel_roles: list[str] = Field(default_factory=list)
    available_services: list[ServiceRoleOut] = Field(default_factory=list)


class UserRolesUpdate(BaseModel):
    roles: list[str] = Field(default_factory=list)


class S3In(BaseModel):
    endpoint: str
    bucket: str
    signing: bool = False
    virtual_host: bool = False
    presigned: bool = False
    presigned_passthrough: bool = False
    region: str = "us-east-1"
    access_key_env: str | None = None
    secret_key_env: str | None = None
    access_key: str | None = None
    secret_key: str | None = None


class S3Out(BaseModel):
    endpoint: str
    bucket: str
    signing: bool = False
    virtual_host: bool = False
    presigned: bool = False
    presigned_passthrough: bool = False
    region: str = "us-east-1"
    access_key_env: str | None = None
    secret_key_env: str | None = None
    access_key: str | None = None
    access_key_set: bool = False
    secret_key_set: bool = False


class RouteIn(BaseModel):
    prefix: str
    kind: Literal["http", "ws", "s3", "tcp"] = "http"
    upstream: str | None = None
    ws_upstream: str | None = None
    strip_prefix: bool = False
    app_subpath: bool = False
    login: bool = False
    profile: Literal["default", "bulk", "stream"] | None = None
    roles: list[str] = Field(default_factory=list)
    write_roles: list[str] = Field(default_factory=list)
    allow_all_authenticated: bool = False
    rate_limit_rps: int | None = None
    rate_limit_burst: int | None = None
    s3: S3In | None = None


class RouteOut(RouteIn):
    s3: S3Out | None = None


class PresetS3Out(BaseModel):
    endpoint: str
    bucket: str
    signing: bool = True
    virtual_host: bool = False
    presigned: bool = False
    presigned_passthrough: bool = False
    region: str = "us-east-1"


class PresetEndpointOut(BaseModel):
    name: str
    internal_port: int
    prefix: str
    kind: Literal["http", "ws", "s3", "tcp"] = "http"
    upstream: str | None = None
    ws_upstream: str | None = None
    login: bool = False
    app_subpath: bool = False
    strip_prefix: bool = False
    profile: Literal["default", "bulk", "stream"] | None = None
    allow_all_authenticated: bool = False
    tunnel_enabled: bool = False
    s3: PresetS3Out | None = None


class PresetOut(BaseModel):
    id: str
    name: str
    description: str
    logo: str
    image: str
    image_source: Literal["docker", "fallback"]
    command: str | None = None
    endpoints: list[PresetEndpointOut]


class EndpointIn(RouteIn):
    name: str = "default"
    internal_port: int
    tunnel_enabled: bool = False
    tunnel_name: str | None = None
    tunnel_host: str | None = None


class EndpointOut(EndpointIn):
    id: int


class ServiceCreate(BaseModel):
    slug: str
    name: str
    description: str | None = None
    image: str = ""
    internal_port: int | None = None
    volumes: list[str] = Field(default_factory=list)
    command: str | None = None
    healthcheck: str | None = None
    advanced_yaml: str | None = None
    restart_policy: str = "unless-stopped"
    enabled: bool = True
    tunnel_enabled: bool = False
    route: RouteIn | None = None
    endpoints: list[EndpointIn] = Field(default_factory=list)


class ServiceUpdate(BaseModel):
    version: int
    name: str | None = None
    description: str | None = None
    image: str | None = None
    internal_port: int | None = None
    volumes: list[str] | None = None
    command: str | None = None
    healthcheck: str | None = None
    advanced_yaml: str | None = None
    restart_policy: str | None = None
    enabled: bool | None = None
    tunnel_enabled: bool | None = None
    route: RouteIn | None = None
    endpoints: list[EndpointIn] | None = None


class EnvVarIn(BaseModel):
    key: str
    value: str | None = None
    is_secret: bool = False


class EnvSetIn(BaseModel):
    vars: list[EnvVarIn] = Field(default_factory=list)


class EnvVarOut(BaseModel):
    key: str
    is_secret: bool
    value: str | None = None
    value_set: bool = True
    updated_at: datetime


class ServiceOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None = None
    image: str
    managed: bool = False
    stack_service: bool = False
    internal_port: int
    container_name: str | None = None
    deploy_path: str | None = None
    volumes: list[str] = Field(default_factory=list)
    command: str | None = None
    healthcheck: str | None = None
    advanced_yaml: str | None = None
    restart_policy: str
    enabled: bool
    tunnel_enabled: bool
    route: RouteOut
    endpoints: list[EndpointOut] = Field(default_factory=list)
    service_roles: list[str] = Field(default_factory=list)
    version: int
    created_at: datetime
    updated_at: datetime


class ServiceDetailOut(ServiceOut):
    env: list[EnvVarOut] = Field(default_factory=list)


class StackApplyOut(BaseModel):
    service_id: int
    target: str
    state: str = "applied"
    output: str = ""


class GatewayStatusOut(BaseModel):
    container: str
    config_file: str
    config_exists: bool
    route_count: int
    health: Literal["ok", "error", "unknown"] = "unknown"
    detail: str | None = None
    last_apply_at: datetime | None = None
    last_apply_result: Literal["ok", "error"] | None = None


class GatewayValidateOut(BaseModel):
    valid: bool
    route_count: int
    output: str = ""


class GatewayApplyOut(BaseModel):
    applied: bool
    rolled_back: bool = False
    route_count: int
    health: Literal["ok", "error", "unknown"] = "unknown"
    backup: str | None = None
    output: str = ""
    preserved_count: int = 0
    preserved_routes: list[str] = Field(default_factory=list)


class ServiceStatusOut(BaseModel):
    service_id: int
    project: str
    compose_file: str
    deployed: bool
    state: Literal["running", "partial", "stopped", "unknown"]
    containers: list[dict[str, Any]] = Field(default_factory=list)
    detail: str | None = None


class DeployActionOut(BaseModel):
    service_id: int
    project: str
    action: Literal["deploy", "start", "stop", "restart"]
    state: Literal["running", "partial", "stopped", "unknown"]
    containers: list[dict[str, Any]] = Field(default_factory=list)
    output: str = ""


class ServiceLogsOut(BaseModel):
    service_id: int
    project: str
    output: str
