"""Generate a Docker Compose file for the local client bridge.

The document is built from the HTTP/WS routes and tunnel-enabled endpoints the
current identity may use, so it replaces the old placeholder template. It
carries no secrets: the bridge signs in with the Keycloak device-code flow.
"""

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from requests.utils import default_user_agent
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.config import Settings
from app.models.db import Service
from app.services.auth import Identity
from app.services.endpoints import (
    endpoint_route_name,
    resolved_tunnel_name,
    service_endpoints,
    tunnel_role_for_name,
)

FIRST_UNPRIVILEGED_PORT = 1024
LAST_PORT = 65535


class ClientComposeError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra


@dataclass(frozen=True)
class TunnelAccess:
    name: str
    role: str
    port: int


@dataclass(frozen=True)
class HttpAccess:
    name: str
    port: int
    prefix: str


def _endpoint_roles(endpoint) -> list[str]:
    try:
        value = json.loads(endpoint.roles or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [role for role in value if isinstance(role, str)] if isinstance(value, list) else []


def accessible_http_services(
    session: Session, identity: Identity
) -> list[HttpAccess]:
    """HTTP/WS routes the identity may use through a local HTTPS proxy.

    Only explicit access decisions are included: ``allow_all_authenticated`` or
    at least one matching read role. A legacy route with no roles is omitted
    rather than silently exposed to every account.
    """
    services = session.exec(
        select(Service)
        .where(Service.enabled.is_(True))
        .options(selectinload(Service.endpoints))
        .order_by(Service.slug)
    ).all()
    entries: list[HttpAccess] = []
    for service in services:
        for endpoint in service_endpoints(service):
            if endpoint.kind not in ("http", "ws"):
                continue
            if not identity.dev:
                roles = _endpoint_roles(endpoint)
                if not endpoint.allow_all_authenticated and not (
                    set(roles) & set(identity.roles)
                ):
                    continue
            entries.append(
                HttpAccess(
                    name=endpoint_route_name(service.slug, endpoint),
                    port=endpoint.internal_port,
                    prefix=endpoint.prefix,
                )
            )
    return sorted(entries, key=lambda entry: entry.name)


def accessible_tunnels(session: Session, identity: Identity) -> list[TunnelAccess]:
    services = session.exec(
        select(Service)
        .where(Service.enabled.is_(True))
        .options(selectinload(Service.endpoints))
        .order_by(Service.slug)
    ).all()
    entries: list[TunnelAccess] = []
    for service in services:
        for endpoint in service_endpoints(service):
            name = resolved_tunnel_name(service.slug, endpoint)
            if name is None:
                continue
            role = tunnel_role_for_name(name)
            if not identity.dev and role not in identity.roles:
                continue
            entries.append(TunnelAccess(name=name, role=role, port=endpoint.internal_port))
    return sorted(entries, key=lambda entry: entry.name)


def _assign_ports(entries: list) -> list[tuple]:
    """Keep the service port when possible; the container runs as nobody."""
    used: set[int] = set()
    assigned: list[tuple] = []
    for entry in entries:
        port = max(entry.port, FIRST_UNPRIVILEGED_PORT)
        while port in used:
            port += 1
            if port > LAST_PORT:
                port = FIRST_UNPRIVILEGED_PORT
        used.add(port)
        assigned.append((entry, port))
    return assigned


def _quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return '"' + escaped + '"'


def _reject_unsafe_url(url: str, setting: str) -> None:
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        raise ClientComposeError(
            503,
            "client_compose_misconfigured",
            f"{setting} contains control characters",
        )
    parts = urlsplit(url)
    if parts.username or parts.password or parts.fragment or parts.query:
        raise ClientComposeError(
            503,
            "client_compose_misconfigured",
            f"{setting} must not contain credentials, a query or a fragment",
        )


def _client_urls(settings: Settings) -> tuple[str, str, str, bool]:
    missing = []
    websocket = (settings.client_gateway_ws_url or "").strip()
    if not websocket:
        missing.append("WEBAPP_CLIENT_GATEWAY_WS_URL")
    token = (settings.client_token_url or "").strip()
    if not token and settings.issuer:
        token = f"{settings.issuer.rstrip('/')}/protocol/openid-connect/token"
    if not token:
        missing.append("WEBAPP_CLIENT_TOKEN_URL (or WEBAPP_KEYCLOAK_ISSUER)")
    client_id = (settings.client_keycloak_client_id or "").strip()
    if not client_id:
        missing.append("WEBAPP_CLIENT_KEYCLOAK_ID")
    if missing:
        raise ClientComposeError(
            503,
            "client_compose_misconfigured",
            "The panel is missing the client bridge settings: " + ", ".join(missing),
            missing=missing,
        )

    websocket_parts = urlsplit(websocket)
    token_parts = urlsplit(token)
    _reject_unsafe_url(websocket, "WEBAPP_CLIENT_GATEWAY_WS_URL")
    _reject_unsafe_url(token, "WEBAPP_CLIENT_TOKEN_URL")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in client_id):
        raise ClientComposeError(
            503,
            "client_compose_misconfigured",
            "WEBAPP_CLIENT_KEYCLOAK_ID contains control characters",
        )
    insecure = websocket_parts.scheme == "ws" or token_parts.scheme == "http"
    allowed_ws = ("wss", "ws") if settings.dev else ("wss",)
    allowed_http = ("https", "http") if settings.dev else ("https",)
    if (
        websocket_parts.scheme not in allowed_ws
        or websocket_parts.netloc == ""
        or token_parts.scheme not in allowed_http
        or token_parts.netloc == ""
    ):
        raise ClientComposeError(
            503,
            "client_compose_insecure",
            "WEBAPP_CLIENT_GATEWAY_WS_URL must use wss:// and the token endpoint "
            "must use https:// outside development",
        )
    return websocket, token, client_id, insecure


def _http_base(websocket: str) -> str:
    parts = urlsplit(websocket)
    scheme = "https" if parts.scheme == "wss" else "http"
    path = parts.path.rstrip("/")
    if path.endswith("/tunnel"):
        path = path[: -len("/tunnel")]
    return f"{scheme}://{parts.netloc}{path}"


def render(session: Session, identity: Identity, settings: Settings) -> str:
    websocket, token, client_id, insecure = _client_urls(settings)
    tunnels = accessible_tunnels(session, identity)
    http_services = accessible_http_services(session, identity)
    entries = tunnels + http_services
    if not entries:
        raise ClientComposeError(
            409,
            "no_client_services",
            "No enabled HTTP, WebSocket or tunnel services are assigned to this account",
        )
    assigned = _assign_ports(entries)
    assigned_tunnels = [
        (entry, port) for entry, port in assigned if isinstance(entry, TunnelAccess)
    ]
    assigned_http = [
        (entry, port) for entry, port in assigned if isinstance(entry, HttpAccess)
    ]

    lines = [
        "# Vindegis client bridge",
        "# No credentials are embedded: the bridge signs in through the Keycloak",
        "# device-code flow. Keep this file out of version control if you change it.",
        "#",
        "# Build the image once from the Vindegis repository (this file goes in its",
        "# root, or set VINDEGIS_CLIENT_SOURCE to the client/ directory):",
        "#   docker compose up -d --build",
        "#",
        "# Local ports default to the service port (privileged ports move to 1024+).",
        "# Edit the host side if a port is already in use on your machine.",
        "name: vindegis-client",
        "",
        "services:",
        "  client:",
        "    image: vindegis-client:latest",
        "    build:",
        "      context: ${VINDEGIS_CLIENT_SOURCE:-./client}",
        "    restart: unless-stopped",
        "    ports:",
    ]
    for entry, port in assigned:
        if isinstance(entry, HttpAccess):
            lines.append(f"      # {entry.name} https {entry.prefix}")
        else:
            lines.append(f"      # {entry.name} tunnel")
        lines.append(f'      - "127.0.0.1:{port}:{port}"')
    lines.extend(
        [
            "    environment:",
            f"      GATEWAY_WS_URL: {_quote(websocket)}",
            f"      KEYCLOAK_TOKEN_URL: {_quote(token)}",
            f"      KEYCLOAK_CLIENT_ID: {_quote(client_id)}",
            # reuse the UA the panel already uses for Keycloak; edges/WAFs may
            # block the bridge's default Python-urllib UA with a 403
            f"      USER_AGENT: {_quote((settings.keycloak_user_agent or default_user_agent()).strip())}",
            '      USE_DEVICE_CODE: "1"',
            '      TOKEN_REFRESH_MARGIN: "60"',
            "      TUNNEL_SERVICES: "
            + _quote(",".join(f"{entry.name}={port}" for entry, port in assigned_tunnels)),
            '      LOCAL_BIND: "0.0.0.0"',
            '      ALLOW_NON_LOOPBACK_BIND: "1"',
        ]
    )
    if assigned_http:
        http_base = _http_base(websocket)
        lines.extend(
            [
                f"      GATEWAY_HTTP_URL: {_quote(http_base)}",
                "      HTTP_SERVICES: "
                + _quote(
                    ",".join(
                        f"{entry.name}={port}={entry.prefix}"
                        for entry, port in assigned_http
                    )
                ),
            ]
        )
    if insecure:
        lines.append('      ALLOW_INSECURE_TRANSPORT: "1"')
    lines.extend(
        [
            "    read_only: true",
            "    tmpfs:",
            "      - /tmp:rw,noexec,nosuid,mode=1777",
            "    cap_drop:",
            "      - ALL",
            "    security_opt:",
            "      - no-new-privileges:true",
            "",
        ]
    )
    return "\n".join(lines)
