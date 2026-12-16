from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from requests.utils import default_user_agent

TIMEOUT_MAX_SECONDS = 3600


class Settings(BaseSettings):
    """Deployment configuration, read from WEBAPP_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="WEBAPP_", env_file=".env", extra="ignore")

    app_name: str = "Vindegis Console"
    environment: str = "development"
    log_level: str = "INFO"
    dev: bool = False

    db_url: str = "sqlite:///./data/webapp.db"

    max_body_bytes: int = 1_048_576

    rate_limit_enabled: bool = True
    rate_limit_requests: int = 1200
    rate_limit_window_seconds: int = 60

    secret_key: str = ""
    secret_key_previous: str = ""

    service_root: str = "/srv/vindegis/services"
    service_network: str = "vindegis-services"
    gateway_container: str = "vindegis-gateway"
    gateway_routes_path: str = "/gateway-config/routes.json"
    gateway_routes_mode: str = Field(default="0644", pattern=r"^0?[0-7]{3}$")
    tunnel_map_path: str = "/tunnel-config/services.json"
    # mirrors the tunnel's TUNNEL_ALLOW_HOST_TARGETS; when enabled, unmanaged
    # endpoints may target a known host-gateway alias (single port only)
    tunnel_allow_host_targets: bool = False
    stack_compose_file: str = ""
    stack_project_dir: str = ""
    stack_project: str = ""
    gateway_timeout_seconds: int = Field(default=20, gt=0, le=TIMEOUT_MAX_SECONDS)
    gateway_health_timeout_seconds: int = Field(default=10, gt=0, le=TIMEOUT_MAX_SECONDS)
    compose_timeout_seconds: int = Field(default=120, gt=0, le=TIMEOUT_MAX_SECONDS)
    docker_binary: str = "docker"
    docker_socket_path: str = "/var/run/docker.sock"
    # fail startup when the Docker socket is unusable (set by the all-in-one
    # stack so a wrong DOCKER_SOCKET_GID cannot leave a "healthy" dead panel)
    docker_required: bool = False

    admin_role: str = "vindegis-admin"
    operator_role: str = "vindegis-operator"
    viewer_role: str = "vindegis-viewer"

    keycloak_url: str = ""
    keycloak_realm: str = "vindegis"
    keycloak_client_id: str = "vindegis-admin"
    keycloak_audience: str = ""
    keycloak_issuer: str = ""
    keycloak_jwks_url: str = ""
    keycloak_user_agent: str = Field(default_factory=default_user_agent)
    keycloak_timeout_seconds: int = Field(
        default=10, gt=0, le=TIMEOUT_MAX_SECONDS
    )
    keycloak_admin_client_id: str = "vindegis-admin-service"
    keycloak_admin_client_secret: str = ""
    keycloak_admin_verify_tls: bool = True
    # Public endpoints for the download-only client bridge compose. The bridge
    # is a public client: only the token URL and client id are embedded.
    client_gateway_ws_url: str = ""
    client_token_url: str = ""
    client_keycloak_client_id: str = "vindegis-cli"
    # Public gateway base used by the panel to build "open route" links. When
    # empty it is derived from WEBAPP_CLIENT_GATEWAY_WS_URL by removing the
    # trailing /tunnel and mapping wss/ws to https/http.
    public_gateway_url: str = ""
    auth_leeway_seconds: int = 10

    @field_validator("tunnel_allow_host_targets", mode="before")
    @classmethod
    def _empty_host_flag_is_false(cls, value):
        if isinstance(value, str) and value.strip() == "":
            return False
        return value

    @field_validator("public_gateway_url")
    @classmethod
    def _public_gateway_url_is_safe(cls, value):
        text = (value or "").strip()
        if not text:
            return ""
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in text):
            raise ValueError("WEBAPP_PUBLIC_GATEWAY_URL must not contain control characters")
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(
                "WEBAPP_PUBLIC_GATEWAY_URL must be an absolute http:// or https:// URL"
            )
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError(
                "WEBAPP_PUBLIC_GATEWAY_URL must not contain credentials, a query or a fragment"
            )
        return text.rstrip("/")

    dev_user_sub: str = "dev-admin"
    dev_user_email: str = "admin@localhost"
    dev_user_name: str = "Local Admin"

    base_path: str = "/"

    @property
    def issuer(self) -> str:
        if self.keycloak_issuer:
            return self.keycloak_issuer.rstrip("/")
        return f"{self.keycloak_url.rstrip('/')}/realms/{self.keycloak_realm}"

    @property
    def resolved_public_gateway_url(self) -> str:
        if self.public_gateway_url:
            return self.public_gateway_url
        raw = (self.client_gateway_ws_url or "").strip()
        if not raw:
            return ""
        parts = urlsplit(raw)
        if (
            parts.scheme not in ("ws", "wss")
            or not parts.netloc
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            return ""
        scheme = "https" if parts.scheme == "wss" else "http"
        path = parts.path.rstrip("/")
        if path.endswith("/tunnel"):
            path = path[: -len("/tunnel")]
        return f"{scheme}://{parts.netloc}{path}".rstrip("/")

    @property
    def jwks_url(self) -> str:
        if self.keycloak_jwks_url:
            return self.keycloak_jwks_url
        return f"{self.issuer}/protocol/openid-connect/certs"

    @property
    def expected_audiences(self) -> list[str]:
        configured = [item.strip() for item in self.keycloak_audience.split(",") if item.strip()]
        return configured or ([self.keycloak_client_id] if self.keycloak_client_id else [])

    @property
    def panel_roles(self) -> tuple[str, str, str]:
        return self.admin_role, self.operator_role, self.viewer_role

    @property
    def stack_enabled(self) -> bool:
        return bool(self.stack_compose_file.strip())

    @property
    def keycloak_admin_configured(self) -> bool:
        return bool(
            self.keycloak_url
            and self.keycloak_admin_client_id
            and self.keycloak_admin_client_secret
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
