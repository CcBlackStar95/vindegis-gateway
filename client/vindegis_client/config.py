"""Configuration for the Vindegis client bridge."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import urlsplit

DEFAULT_SERVICES = "mongo=27017"
DEFAULT_ENV_BIND = "127.0.0.1"
DEFAULT_API_BIND = "127.0.0.1"
DEFAULT_MAX_FRAME_BYTES = 64 * 1024 * 1024
DEFAULT_USER_AGENT = "vindegis-client"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/callback"
DEFAULT_CALLBACK_TIMEOUT = 300
MIN_MAX_FRAME_BYTES = 1 * 1024 * 1024
MAX_MAX_FRAME_BYTES = 256 * 1024 * 1024
_SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _validate_url(name: str, value: str, schemes: tuple[str, ...]) -> str:
    text = (value or "").strip()
    if not text:
        return text
    if any(ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F for char in text):
        raise ValueError(f"{name} must not contain control characters")
    parts = urlsplit(text)
    if parts.username or parts.password or parts.fragment or parts.query:
        raise ValueError(
            f"{name} must not contain credentials, a query or a fragment"
        )
    if parts.scheme not in schemes:
        raise ValueError(f"{name} scheme must be one of {', '.join(schemes)}")
    return text
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}


def parse_services(raw: str, *, allow_empty: bool = False) -> dict[str, int]:
    """Parse ``service=local_port[,service=local_port...]``."""

    services: dict[str, int] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, sep, port = item.partition("=")
        name, port = name.strip(), port.strip()
        if not sep or not name or not port.isdigit():
            raise ValueError(
                f"TUNNEL_SERVICES: bad entry {item!r} (expected service=local_port)"
            )
        port_number = int(port)
        if not 1 <= port_number <= 65535:
            raise ValueError(f"TUNNEL_SERVICES: bad port {port_number}")
        if port_number in services.values():
            raise ValueError(f"TUNNEL_SERVICES: duplicate local port {port_number}")
        services[name] = port_number
    if not services and not allow_empty:
        raise ValueError("TUNNEL_SERVICES is empty")
    return services


@dataclass(frozen=True)
class HttpService:
    """One local HTTP/WebSocket listener forwarded to a gateway route."""

    name: str
    port: int
    prefix: str


def _normalise_prefix(value: str) -> str:
    prefix = (value or "").strip()
    if not prefix.startswith("/"):
        raise ValueError("HTTP_SERVICES: prefix must start with /")
    if any(ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F for char in prefix):
        raise ValueError("HTTP_SERVICES: prefix must not contain control characters")
    if any(char.isspace() for char in prefix):
        raise ValueError("HTTP_SERVICES: prefix must not contain whitespace")
    if "?" in prefix or "#" in prefix:
        raise ValueError("HTTP_SERVICES: prefix must not contain a query or fragment")
    if "=" in prefix:
        raise ValueError("HTTP_SERVICES: prefix must not contain =")
    segments = prefix.split("/")
    if any(segment == ".." for segment in segments):
        raise ValueError("HTTP_SERVICES: prefix must not contain ..")
    return prefix.rstrip("/") or "/"


def parse_http_services(raw: str) -> dict[str, HttpService]:
    """Parse ``service=local_port=/prefix[,service=local_port=/prefix...]``."""

    services: dict[str, HttpService] = {}
    used_ports: set[int] = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, sep, rest = item.partition("=")
        port, sep2, prefix = rest.partition("=")
        name, port, prefix = name.strip(), port.strip(), prefix.strip()
        if not sep or not sep2 or not name or not port.isdigit():
            raise ValueError(
                "HTTP_SERVICES: bad entry "
                f"{item!r} (expected service=local_port=/prefix)"
            )
        if not _SERVICE_NAME.fullmatch(name) or name in (".", ".."):
            raise ValueError(f"HTTP_SERVICES: invalid service name {name!r}")
        port_number = int(port)
        if not 1 <= port_number <= 65535:
            raise ValueError(f"HTTP_SERVICES: bad port {port_number}")
        if port_number in used_ports:
            raise ValueError(f"HTTP_SERVICES: duplicate local port {port_number}")
        if name in services:
            raise ValueError(f"HTTP_SERVICES: duplicate service {name!r}")
        used_ports.add(port_number)
        services[name] = HttpService(
            name=name,
            port=port_number,
            prefix=_normalise_prefix(prefix),
        )
    return services


def _normalise_http_services(
    services: Mapping[str, HttpService],
) -> dict[str, HttpService]:
    try:
        items = services.items()
    except AttributeError as exc:
        raise ValueError(
            "HTTP_SERVICES must map service names to HttpService entries"
        ) from exc
    normalised: dict[str, HttpService] = {}
    used_ports: set[int] = set()
    for name, entry in items:
        name = str(name).strip()
        if not name or not _SERVICE_NAME.fullmatch(name) or name in (".", ".."):
            raise ValueError(f"HTTP_SERVICES: invalid service name {name!r}")
        if not isinstance(entry, HttpService):
            raise ValueError(
                "HTTP_SERVICES must use HttpService(name, port, prefix) entries"
            )
        if not 1 <= int(entry.port) <= 65535:
            raise ValueError(f"HTTP_SERVICES: bad port {entry.port!r}")
        if int(entry.port) in used_ports:
            raise ValueError(f"HTTP_SERVICES: duplicate local port {entry.port}")
        used_ports.add(int(entry.port))
        normalised[name] = HttpService(
            name=name,
            port=int(entry.port),
            prefix=_normalise_prefix(entry.prefix),
        )
    return normalised


def _env_flag(raw: str) -> bool:
    return raw.lower() in ("1", "true", "yes")


def _validate_redirect_uri(raw: str) -> str:
    """Return a safe loopback redirect URI or raise ``ValueError``."""
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("OAUTH_REDIRECT_URI is not a valid URL") from exc
    if parsed.scheme != "http":
        raise ValueError("OAUTH_REDIRECT_URI must use http:// on a loopback host")
    if parsed.username or parsed.password:
        raise ValueError("OAUTH_REDIRECT_URI must not contain credentials")
    if (parsed.hostname or "").lower() not in _LOOPBACK_HOSTS:
        raise ValueError("OAUTH_REDIRECT_URI must use a loopback host")
    if not port:
        raise ValueError("OAUTH_REDIRECT_URI must include an explicit port")
    if parsed.query or parsed.fragment:
        raise ValueError("OAUTH_REDIRECT_URI must not contain a query or fragment")
    if not parsed.path or parsed.path == "/":
        raise ValueError("OAUTH_REDIRECT_URI must include a callback path")
    return raw


def _normalise_services(services: Mapping[str, int]) -> dict[str, int]:
    normalised: dict[str, int] = {}
    try:
        items = services.items()
    except AttributeError as exc:
        raise ValueError("TUNNEL_SERVICES must map service names to local ports") from exc
    for name, port in items:
        name = str(name).strip()
        if not name or not _SERVICE_NAME.fullmatch(name) or name in (".", ".."):
            raise ValueError(f"TUNNEL_SERVICES: invalid service name {name!r}")
        if isinstance(port, bool):
            raise ValueError(f"TUNNEL_SERVICES: bad port {port!r}")
        try:
            port_number = int(port)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"TUNNEL_SERVICES: bad port {port!r}") from exc
        if not 1 <= port_number <= 65535:
            raise ValueError(f"TUNNEL_SERVICES: bad port {port_number}")
        if port_number in normalised.values():
            raise ValueError(f"TUNNEL_SERVICES: duplicate local port {port_number}")
        normalised[name] = port_number
    return normalised


@dataclass(frozen=True)
class BridgeConfig:
    """Validated client bridge configuration.

    Construct it directly, with :meth:`from_env`, or through
    :func:`vindegis_client.start_tunnel`.
    """

    gateway_ws_url: str
    services: Mapping[str, int] = field(default_factory=lambda: {"mongo": 27017})
    gateway_http_url: str = ""
    http_services: Mapping[str, HttpService] = field(default_factory=dict)
    token_endpoint: str = ""
    client_id: str = ""
    client_secret: str = ""
    username: str = ""
    password: str = ""
    device_authorization_endpoint: str = ""
    authorization_endpoint: str = ""
    use_device_code: bool = False
    use_loopback_pkce: bool = False
    allow_password_grant: bool = False
    redirect_uri: str = DEFAULT_REDIRECT_URI
    callback_timeout: int = DEFAULT_CALLBACK_TIMEOUT
    refresh_token: str = ""
    refresh_token_file: str = ""
    bind: str = DEFAULT_API_BIND
    allow_non_loopback_bind: bool = False
    token_refresh_margin: int = 60
    allow_no_auth: bool = False
    allow_insecure_transport: bool = False
    max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES
    user_agent: str = DEFAULT_USER_AGENT
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        url = _validate_url(
            "GATEWAY_WS_URL", self.gateway_ws_url, ("ws", "wss")
        ).rstrip("/")
        if not url.startswith(("ws://", "wss://")):
            raise ValueError("GATEWAY_WS_URL must start with ws:// or wss://")
        object.__setattr__(self, "gateway_ws_url", url)
        object.__setattr__(
            self,
            "token_endpoint",
            _validate_url(
                "KEYCLOAK_TOKEN_URL", self.token_endpoint, ("http", "https")
            ),
        )
        services = _normalise_services(self.services)
        http_services = _normalise_http_services(self.http_services)
        object.__setattr__(self, "services", services)
        object.__setattr__(self, "http_services", http_services)
        http_url = _validate_url(
            "GATEWAY_HTTP_URL", self.gateway_http_url, ("http", "https")
        ).rstrip("/")
        object.__setattr__(self, "gateway_http_url", http_url)
        if not services and not http_services:
            raise ValueError(
                "set TUNNEL_SERVICES or HTTP_SERVICES to expose at least one port"
            )
        if http_services and not http_url:
            raise ValueError("GATEWAY_HTTP_URL is required when HTTP_SERVICES is set")
        overlap = set(services.values()) & {
            entry.port for entry in http_services.values()
        }
        if overlap:
            raise ValueError(
                "local port "
                + ", ".join(str(port) for port in sorted(overlap))
                + " is used by both TUNNEL_SERVICES and HTTP_SERVICES"
            )

        if not (self.bind or "").strip():
            raise ValueError("LOCAL_BIND must not be empty")
        object.__setattr__(self, "bind", self.bind.strip())
        object.__setattr__(
            self, "allow_non_loopback_bind", bool(self.allow_non_loopback_bind)
        )
        if (self.bind.lower() not in ("127.0.0.1", "::1", "[::1]", "localhost")
                and not self.allow_non_loopback_bind):
            raise ValueError(
                "LOCAL_BIND must be loopback; set ALLOW_NON_LOOPBACK_BIND=1 only "
                "when the listener is protected by the container/host network"
            )

        if isinstance(self.token_refresh_margin, bool):
            raise ValueError("TOKEN_REFRESH_MARGIN must be an integer")
        try:
            margin = int(self.token_refresh_margin)
        except (TypeError, ValueError) as exc:
            raise ValueError("TOKEN_REFRESH_MARGIN must be an integer") from exc
        if margin < 0:
            raise ValueError("TOKEN_REFRESH_MARGIN must not be negative")
        object.__setattr__(self, "token_refresh_margin", margin)

        object.__setattr__(self, "log_level", (self.log_level or "INFO").upper())

        user_agent = (self.user_agent or DEFAULT_USER_AGENT).strip()
        if any(
            ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F for char in user_agent
        ):
            raise ValueError("USER_AGENT must not contain control characters")
        if len(user_agent) > 512:
            raise ValueError("USER_AGENT must be at most 512 characters")
        object.__setattr__(self, "user_agent", user_agent)

        object.__setattr__(
            self,
            "device_authorization_endpoint",
            _validate_url(
                "KEYCLOAK_DEVICE_URL",
                self.device_authorization_endpoint,
                ("http", "https"),
            ),
        )
        object.__setattr__(
            self,
            "authorization_endpoint",
            _validate_url(
                "KEYCLOAK_AUTH_URL",
                self.authorization_endpoint,
                ("http", "https"),
            ),
        )
        object.__setattr__(self, "use_device_code", bool(self.use_device_code))
        object.__setattr__(self, "use_loopback_pkce", bool(self.use_loopback_pkce))
        object.__setattr__(
            self, "allow_password_grant", bool(self.allow_password_grant)
        )
        if (self.username or self.password) and not self.allow_password_grant:
            raise ValueError(
                "USERNAME/PASSWORD (password grant) is disabled because it bypasses "
                "MFA; use USE_LOOPBACK_PKCE=1 or USE_DEVICE_CODE=1, or set "
                "ALLOW_PASSWORD_GRANT=1 for a non-MFA legacy setup"
            )
        object.__setattr__(self, "redirect_uri", (self.redirect_uri or "").strip())

        if isinstance(self.callback_timeout, bool):
            raise ValueError("OAUTH_CALLBACK_TIMEOUT must be an integer")
        try:
            callback_timeout = int(self.callback_timeout)
        except (TypeError, ValueError) as exc:
            raise ValueError("OAUTH_CALLBACK_TIMEOUT must be an integer") from exc
        if callback_timeout <= 0:
            raise ValueError("OAUTH_CALLBACK_TIMEOUT must be positive")
        object.__setattr__(self, "callback_timeout", callback_timeout)

        object.__setattr__(self, "refresh_token_file", (self.refresh_token_file or "").strip())
        if self.refresh_token_file and os.path.isdir(self.refresh_token_file):
            raise ValueError("REFRESH_TOKEN_FILE must be a file, not a directory")

        if isinstance(self.max_frame_bytes, bool):
            raise ValueError("MAX_FRAME_BYTES must be an integer")
        try:
            frame_limit = int(self.max_frame_bytes)
        except (TypeError, ValueError) as exc:
            raise ValueError("MAX_FRAME_BYTES must be an integer") from exc
        if not MIN_MAX_FRAME_BYTES <= frame_limit <= MAX_MAX_FRAME_BYTES:
            raise ValueError(
                "MAX_FRAME_BYTES must be between 1 MiB and 256 MiB"
            )
        object.__setattr__(self, "max_frame_bytes", frame_limit)

        if not self.allow_no_auth:
            if not self.token_endpoint or not self.client_id:
                raise ValueError("KEYCLOAK_TOKEN_URL and KEYCLOAK_CLIENT_ID are required")
            if self.use_device_code and self.use_loopback_pkce:
                raise ValueError(
                    "set only one of USE_DEVICE_CODE=1 and USE_LOOPBACK_PKCE=1"
                )
            if (
                not self.refresh_token
                and not (self.username and self.password)
                and not self.use_device_code
                and not self.use_loopback_pkce
            ):
                raise ValueError(
                    "set USERNAME and PASSWORD, REFRESH_TOKEN, "
                    "USE_LOOPBACK_PKCE=1, or USE_DEVICE_CODE=1"
                )
            if self.use_loopback_pkce:
                if not self.authorization_endpoint:
                    if self.token_endpoint.lower().endswith("/token"):
                        object.__setattr__(
                            self,
                            "authorization_endpoint",
                            self.token_endpoint[: -len("/token")] + "/auth",
                        )
                    else:
                        raise ValueError(
                            "KEYCLOAK_AUTH_URL is required when USE_LOOPBACK_PKCE=1 "
                            "and the token URL does not end in /token"
                        )
                object.__setattr__(
                    self,
                    "redirect_uri",
                    _validate_redirect_uri(self.redirect_uri),
                )
            if self.use_device_code and not self.device_authorization_endpoint:
                if self.token_endpoint.lower().endswith("/token"):
                    object.__setattr__(
                        self,
                        "device_authorization_endpoint",
                        self.token_endpoint[: -len("/token")] + "/auth/device",
                    )
                else:
                    raise ValueError(
                        "KEYCLOAK_DEVICE_URL is required when USE_DEVICE_CODE=1 and "
                        "the token URL does not end in /token"
                    )
            # A bearer token or the password-grant body must not cross the
            # network in cleartext. Dev/legacy setups can opt out explicitly.
            if not self.allow_insecure_transport:
                if not self.gateway_ws_url.lower().startswith("wss://"):
                    raise ValueError(
                        "GATEWAY_WS_URL must use wss:// when authentication is enabled "
                        "(set ALLOW_INSECURE_TRANSPORT=1 for a trusted local test)"
                    )
                if not self.token_endpoint.lower().startswith("https://"):
                    raise ValueError(
                        "KEYCLOAK_TOKEN_URL must use https:// when authentication is "
                        "enabled (set ALLOW_INSECURE_TRANSPORT=1 for a trusted local test)"
                    )
                if self.http_services and not self.gateway_http_url.lower().startswith(
                    "https://"
                ):
                    raise ValueError(
                        "GATEWAY_HTTP_URL must use https:// when authentication is "
                        "enabled (set ALLOW_INSECURE_TRANSPORT=1 for a trusted local test)"
                    )
                if self.use_device_code and not self.device_authorization_endpoint.lower().startswith("https://"):
                    raise ValueError(
                        "KEYCLOAK_DEVICE_URL must use https:// when authentication is "
                        "enabled (set ALLOW_INSECURE_TRANSPORT=1 for a trusted local test)"
                    )
                if self.use_loopback_pkce and not self.authorization_endpoint.lower().startswith("https://"):
                    raise ValueError(
                        "KEYCLOAK_AUTH_URL must use https:// when authentication is "
                        "enabled (set ALLOW_INSECURE_TRANSPORT=1 for a trusted local test)"
                    )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "BridgeConfig":
        """Build a configuration from the documented environment variables."""

        env = os.environ if environ is None else environ
        http_services = parse_http_services(env.get("HTTP_SERVICES", ""))
        if "TUNNEL_SERVICES" in env:
            services = parse_services(
                env.get("TUNNEL_SERVICES", ""),
                allow_empty=bool(http_services),
            )
        elif http_services:
            services = {}
        else:
            services = parse_services(DEFAULT_SERVICES)
        raw_margin = env.get("TOKEN_REFRESH_MARGIN", "60")
        try:
            margin = int(raw_margin)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"TOKEN_REFRESH_MARGIN must be an integer: {raw_margin!r}"
            ) from exc
        return cls(
            gateway_ws_url=env.get("GATEWAY_WS_URL", ""),
            services=services,
            gateway_http_url=env.get("GATEWAY_HTTP_URL", ""),
            http_services=http_services,
            token_endpoint=env.get("KEYCLOAK_TOKEN_URL", ""),
            client_id=env.get("KEYCLOAK_CLIENT_ID", ""),
            client_secret=env.get("KEYCLOAK_CLIENT_SECRET", ""),
            username=env.get("USERNAME", ""),
            password=env.get("PASSWORD", ""),
            device_authorization_endpoint=env.get("KEYCLOAK_DEVICE_URL", ""),
            authorization_endpoint=env.get("KEYCLOAK_AUTH_URL", ""),
            use_device_code=_env_flag(env.get("USE_DEVICE_CODE", "")),
            use_loopback_pkce=_env_flag(env.get("USE_LOOPBACK_PKCE", "")),
            allow_password_grant=_env_flag(env.get("ALLOW_PASSWORD_GRANT", "")),
            redirect_uri=env.get("OAUTH_REDIRECT_URI", DEFAULT_REDIRECT_URI),
            callback_timeout=env.get(
                "OAUTH_CALLBACK_TIMEOUT", str(DEFAULT_CALLBACK_TIMEOUT)
            ),
            refresh_token=env.get("REFRESH_TOKEN", ""),
            refresh_token_file=env.get("REFRESH_TOKEN_FILE", ""),
            bind=env.get("LOCAL_BIND", DEFAULT_ENV_BIND),
            allow_non_loopback_bind=_env_flag(env.get("ALLOW_NON_LOOPBACK_BIND", "")),
            token_refresh_margin=margin,
            allow_no_auth=_env_flag(env.get("ALLOW_NO_AUTH", "")),
            allow_insecure_transport=_env_flag(
                env.get("ALLOW_INSECURE_TRANSPORT", "")
            ),
            max_frame_bytes=env.get("MAX_FRAME_BYTES", str(DEFAULT_MAX_FRAME_BYTES)),
            user_agent=env.get("USER_AGENT", DEFAULT_USER_AGENT),
            log_level=env.get("LOG_LEVEL", "INFO"),
        )
