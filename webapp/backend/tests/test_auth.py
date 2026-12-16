import pytest

from app.config import get_settings


def test_me_requires_a_token(client):
    response = client.get("/api/me")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "missing_token"


def test_config_requires_a_token(client):
    response = client.get("/api/config")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "missing_token"


def test_config_returns_the_derived_public_gateway_url(client, auth_headers):
    response = client.get("/api/config", headers=auth_headers(("vindegis-viewer",)))

    assert response.status_code == 200
    assert response.json() == {
        "public_gateway_url": "https://gateway.test",
        "base_path": "/",
    }


def test_me_returns_roles_from_a_valid_token(client, auth_headers):
    response = client.get("/api/me", headers=auth_headers(("vindegis-viewer", "db-tunnel")))

    assert response.status_code == 200
    body = response.json()
    assert body["sub"] == "user-1"
    assert body["username"] == "tester"
    assert body["roles"] == ["db-tunnel", "vindegis-viewer"]
    assert body["dev"] is False


def test_me_rejects_an_expired_token(client, token_factory):
    from datetime import datetime, timedelta, timezone

    expired = datetime.now(timezone.utc) - timedelta(minutes=5)
    token = token_factory(exp=expired)
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_expired"


def test_me_rejects_a_token_from_another_issuer(client, token_factory):
    token = token_factory(iss="https://other.test/realms/vindegis")
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_issuer"


def test_me_rejects_a_token_for_another_client(client, token_factory):
    token = token_factory(aud="account", azp="another-client")
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_audience"


def test_me_rejects_a_refresh_token(client, token_factory):
    token = token_factory(typ="Refresh")
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_token_type"


def test_me_rejects_a_token_without_typ(client, token_factory):
    token = token_factory(typ=None)
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_token_type"


def test_me_rejects_an_unsigned_token(client, token_factory):
    token = token_factory(algorithm="none", key=None)
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] in {"invalid_token", "invalid_algorithm"}


def test_me_rejects_a_bad_signature(client, token_factory, other_key):
    token = token_factory(key=other_key)
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_signature"


def test_me_dev_bypass_has_no_token(client, monkeypatch):
    monkeypatch.setenv("WEBAPP_DEV", "true")
    get_settings.cache_clear()

    response = client.get("/api/me")

    assert response.status_code == 200
    body = response.json()
    assert body["sub"] == "dev-admin"
    assert body["dev"] is True
    assert set(body["roles"]) == {"vindegis-admin", "vindegis-operator", "vindegis-viewer"}


def test_me_refuses_when_keycloak_is_not_configured(client, token_factory, monkeypatch):
    monkeypatch.delenv("WEBAPP_KEYCLOAK_URL", raising=False)
    monkeypatch.setenv("WEBAPP_KEYCLOAK_ISSUER", "")
    get_settings.cache_clear()
    token = token_factory()

    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "auth_not_configured"


@pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer "])
def test_me_rejects_non_bearer_credentials(client, header):
    response = client.get("/api/me", headers={"Authorization": header})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "missing_token"
