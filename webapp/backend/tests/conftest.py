import atexit
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

TEMP_DIR = tempfile.TemporaryDirectory(prefix="vindegis-webapp-tests-", ignore_cleanup_errors=True)
atexit.register(TEMP_DIR.cleanup)
DB_PATH = Path(TEMP_DIR.name) / "webapp.db"
TUNNEL_MAP_PATH = Path(TEMP_DIR.name) / "tunnel" / "services.json"

BASE_ENV = {
    "WEBAPP_DB_URL": f"sqlite:///{DB_PATH.as_posix()}",
    "WEBAPP_TUNNEL_MAP_PATH": TUNNEL_MAP_PATH.as_posix(),
    "WEBAPP_ENVIRONMENT": "test",
    "WEBAPP_SECRET_KEY": "8f1c2a54d0b94e6f9a3c7d51e28b40f6a1c95d3e7b02648f9c1d5a3e7b02468d",
    "WEBAPP_DEV": "false",
    "WEBAPP_KEYCLOAK_URL": "https://keycloak.test",
    "WEBAPP_KEYCLOAK_REALM": "vindegis",
    "WEBAPP_KEYCLOAK_CLIENT_ID": "vindegis-admin",
    "WEBAPP_KEYCLOAK_AUDIENCE": "",
    "WEBAPP_KEYCLOAK_ISSUER": "",
    "WEBAPP_KEYCLOAK_JWKS_URL": "",
    "WEBAPP_KEYCLOAK_ADMIN_CLIENT_ID": "vindegis-admin-service",
    "WEBAPP_KEYCLOAK_ADMIN_CLIENT_SECRET": "",
    "WEBAPP_KEYCLOAK_ADMIN_VERIFY_TLS": "true",
    "WEBAPP_CLIENT_GATEWAY_WS_URL": "wss://gateway.test/tunnel",
}
os.environ.update(BASE_ENV)

from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import reset_rate_limiter  # noqa: E402
from app.services import auth as auth_service  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ISSUER = "https://keycloak.test/realms/vindegis"
PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = PRIVATE_KEY.public_key()
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client
    from app.db import reset_engine

    reset_engine()


@pytest.fixture(autouse=True)
def clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def clear_retired_tunnel_names(client):
    from sqlmodel import Session, select

    from app.db import get_engine
    from app.models.db import RetiredTunnelName

    with Session(get_engine()) as session:
        for row in session.exec(select(RetiredTunnelName)).all():
            session.delete(row)
        session.commit()


@pytest.fixture(autouse=True)
def local_signing_key(monkeypatch):
    monkeypatch.setattr(auth_service, "_signing_key", lambda token, settings: PUBLIC_KEY)


@pytest.fixture(autouse=True)
def reset_rate_limit():
    reset_rate_limiter()
    yield
    reset_rate_limiter()


def _claims(roles=(), **overrides):
    now = datetime.now(timezone.utc)
    claims = {
        "iss": ISSUER,
        "aud": "vindegis-admin",
        "azp": "vindegis-admin",
        "sub": "user-1",
        "preferred_username": "tester",
        "email": "tester@example.test",
        "name": "Test User",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "typ": "Bearer",
        "realm_access": {"roles": list(roles)},
    }
    claims.update(overrides)
    return claims


@pytest.fixture
def other_key():
    return OTHER_KEY


@pytest.fixture
def token_factory():
    def make(roles=(), key=PRIVATE_KEY, algorithm="RS256", **overrides):
        return jwt.encode(
            _claims(roles, **overrides),
            key,
            algorithm=algorithm,
            headers={"kid": "test-key"},
        )

    return make


@pytest.fixture
def auth_headers(token_factory):
    def make(roles=("vindegis-viewer",), **overrides):
        return {"Authorization": f"Bearer {token_factory(roles, **overrides)}"}

    return make
