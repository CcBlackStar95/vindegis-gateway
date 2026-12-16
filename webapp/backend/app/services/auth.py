import logging
import threading
from dataclasses import dataclass

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from requests.utils import default_user_agent

from app.config import Settings, get_settings
from app.errors import api_error

log = logging.getLogger("webapp.auth")

bearer_scheme = HTTPBearer(auto_error=False)
_jwk_clients: dict[str, jwt.PyJWKClient] = {}
_jwk_lock = threading.Lock()

PANEL_RANK = {"viewer": 1, "operator": 2, "admin": 3}


class AuthError(Exception):
    def __init__(self, status_code: int, code: str, message: str | None = None):
        super().__init__(message or code)
        self.status_code = status_code
        self.code = code
        self.message = message or code


@dataclass(frozen=True)
class Identity:
    sub: str
    username: str | None = None
    email: str | None = None
    name: str | None = None
    roles: frozenset[str] = frozenset()
    dev: bool = False

    @property
    def role_list(self) -> list[str]:
        return sorted(self.roles)

    def _panel_rank(self, role: str) -> int:
        settings = get_settings()
        names = {
            settings.viewer_role: PANEL_RANK["viewer"],
            settings.operator_role: PANEL_RANK["operator"],
            settings.admin_role: PANEL_RANK["admin"],
        }
        return names.get(role, 0)

    def has_role(self, required: str) -> bool:
        required_rank = self._panel_rank(required)
        if required_rank:
            return any(self._panel_rank(role) >= required_rank for role in self.roles)
        return required in self.roles

    def has_any(self, required: tuple[str, ...] | list[str] | set[str]) -> bool:
        return any(self.has_role(role) for role in required)


def dev_identity(settings: Settings) -> Identity:
    return Identity(
        sub=settings.dev_user_sub,
        username="admin",
        email=settings.dev_user_email,
        name=settings.dev_user_name,
        roles=frozenset(settings.panel_roles),
        dev=True,
    )


def auth_configured(settings: Settings) -> bool:
    return bool(settings.keycloak_url or settings.keycloak_issuer)


def _signing_key(token: str, settings: Settings):
    with _jwk_lock:
        client = _jwk_clients.get(settings.jwks_url)
        if client is None:
            client = jwt.PyJWKClient(
                settings.jwks_url,
                cache_keys=True,
                lifespan=300,
                timeout=settings.keycloak_timeout_seconds,
                headers={
                    "User-Agent": settings.keycloak_user_agent
                    or default_user_agent(),
                    "Accept": "application/json",
                },
            )
            _jwk_clients[settings.jwks_url] = client
    return client.get_signing_key_from_jwt(token).key


def _audience_ok(claims: dict, settings: Settings) -> bool:
    expected = settings.expected_audiences
    if not expected:
        return True
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience] if audience else []
    authorized_party = claims.get("azp")
    return authorized_party in expected or any(item in audiences for item in expected)


def identity_from_claims(claims: dict) -> Identity:
    realm_access = claims.get("realm_access") or {}
    roles: set[str] = set()
    if isinstance(realm_access, dict):
        raw_roles = realm_access.get("roles") or []
        if isinstance(raw_roles, list):
            roles = {role for role in raw_roles if isinstance(role, str) and role}

    return Identity(
        sub=str(claims["sub"]),
        username=claims.get("preferred_username"),
        email=claims.get("email"),
        name=claims.get("name"),
        roles=frozenset(roles),
    )


def decode_token(token: str, settings: Settings | None = None) -> Identity:
    settings = settings or get_settings()
    if not auth_configured(settings):
        raise AuthError(503, "auth_not_configured", "Keycloak is not configured")

    try:
        key = _signing_key(token, settings)
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256", "PS256", "ES256"],
            issuer=settings.issuer,
            leeway=settings.auth_leeway_seconds,
            options={"verify_aud": False, "require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError(401, "token_expired") from exc
    except jwt.ImmatureSignatureError as exc:
        raise AuthError(401, "token_not_yet_valid") from exc
    except jwt.InvalidIssuerError as exc:
        raise AuthError(401, "invalid_issuer") from exc
    except jwt.InvalidSignatureError as exc:
        raise AuthError(401, "invalid_signature") from exc
    except jwt.InvalidAlgorithmError as exc:
        raise AuthError(401, "invalid_algorithm") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError(401, "invalid_token") from exc
    except Exception as exc:  # JWKS fetch or key lookup failure
        log.warning("signing key lookup failed: %s", type(exc).__name__)
        raise AuthError(401, "invalid_token") from exc

    token_type = claims.get("typ")
    if str(token_type).lower() != "bearer":
        raise AuthError(401, "invalid_token_type")

    if not _audience_ok(claims, settings):
        raise AuthError(401, "invalid_audience")

    try:
        return identity_from_claims(claims)
    except (KeyError, TypeError) as exc:
        raise AuthError(401, "invalid_token") from exc


def get_current_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Identity:
    settings = get_settings()
    if settings.dev:
        return dev_identity(settings)

    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise api_error(401, "missing_token", headers={"WWW-Authenticate": "Bearer"})

    try:
        return decode_token(credentials.credentials, settings)
    except AuthError as exc:
        raise api_error(
            exc.status_code,
            exc.code,
            str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
