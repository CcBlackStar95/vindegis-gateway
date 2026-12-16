import pytest
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_engine
from app.models.db import Service


def payload(slug: str, port: int = 27017, tunnel: bool = True) -> dict:
    return {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "endpoints": [
            {
                "name": "default",
                "prefix": f"/{slug}",
                "kind": "http",
                "upstream": "http://backend:8080",
                "internal_port": port,
                "tunnel_enabled": tunnel,
                "roles": [f"svc-{slug}-read"],
            }
        ],
    }


def create_service(client, auth_headers, body: dict) -> dict:
    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture(autouse=True)
def cleanup_created_services(client):
    with Session(get_engine()) as session:
        baseline = {row.id for row in session.exec(select(Service)).all()}
    yield
    with Session(get_engine()) as session:
        for service in session.exec(select(Service)).all():
            if service.id not in baseline:
                session.delete(service)
        session.commit()

    from app.services import tunnel as tunnel_service

    with Session(get_engine()) as session:
        tunnel_service.sync(session)


def test_compose_lists_only_assigned_tunnel_services(client, auth_headers):
    create_service(client, auth_headers, payload("mongo-client"))
    create_service(client, auth_headers, payload("redis-client", port=6379))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-mongo-client-tunnel")),
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/yaml")
    assert "docker-compose.yml" in response.headers["content-disposition"]
    body = response.text
    assert 'TUNNEL_SERVICES: "mongo-client=27017"' in body
    assert "redis-client" not in body
    assert '127.0.0.1:27017:27017' in body
    assert 'GATEWAY_WS_URL: "wss://gateway.test/tunnel"' in body
    assert (
        'KEYCLOAK_TOKEN_URL: "https://keycloak.test/realms/vindegis/'
        'protocol/openid-connect/token"' in body
    )
    assert 'KEYCLOAK_CLIENT_ID: "vindegis-cli"' in body
    assert "USER_AGENT:" in body
    assert "PASSWORD" not in body
    assert "CLIENT_SECRET" not in body


def test_compose_requires_a_tunnel_role(client, auth_headers):
    create_service(client, auth_headers, payload("mongo-unassigned"))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_client_services"


def test_compose_avoids_local_port_collisions(client, auth_headers):
    create_service(client, auth_headers, payload("mongo-a"))
    create_service(client, auth_headers, payload("mongo-b"))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(
            ("vindegis-viewer", "svc-mongo-a-tunnel", "svc-mongo-b-tunnel")
        ),
    )

    assert response.status_code == 200, response.text
    assert 'TUNNEL_SERVICES: "mongo-a=27017,mongo-b=27018"' in response.text
    assert '127.0.0.1:27018:27018' in response.text


def test_compose_reports_missing_public_url(client, auth_headers, monkeypatch):
    create_service(client, auth_headers, payload("mongo-misconfigured"))
    monkeypatch.setenv("WEBAPP_CLIENT_GATEWAY_WS_URL", "")
    get_settings.cache_clear()

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-mongo-misconfigured-tunnel")),
    )

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "client_compose_misconfigured"
    assert "WEBAPP_CLIENT_GATEWAY_WS_URL" in detail["missing"]


def test_compose_rejects_cleartext_outside_development(client, auth_headers, monkeypatch):
    create_service(client, auth_headers, payload("mongo-cleartext"))
    monkeypatch.setenv("WEBAPP_CLIENT_GATEWAY_WS_URL", "ws://gateway.test/tunnel")
    get_settings.cache_clear()

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-mongo-cleartext-tunnel")),
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "client_compose_insecure"


def test_compose_uses_the_configured_public_token_url(
    client, auth_headers, monkeypatch
):
    create_service(client, auth_headers, payload("token-url"))
    monkeypatch.setenv("WEBAPP_CLIENT_TOKEN_URL", "https://login.example/token")
    get_settings.cache_clear()

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-token-url-tunnel")),
    )

    assert response.status_code == 200, response.text
    assert (
        'KEYCLOAK_TOKEN_URL: "https://login.example/token"' in response.text
    )


def test_compose_rejects_credentials_in_urls(
    client, auth_headers, monkeypatch
):
    create_service(client, auth_headers, payload("url-creds"))
    monkeypatch.setenv(
        "WEBAPP_CLIENT_GATEWAY_WS_URL", "wss://user:pass@gateway.test/tunnel"
    )
    get_settings.cache_clear()

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-url-creds-tunnel")),
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "client_compose_misconfigured"


def test_custom_tunnel_name_uses_the_gateway_role(client, auth_headers):
    body = {
        "slug": "custom-map",
        "name": "Custom map",
        "image": "",
        "enabled": True,
        "endpoints": [
            {
                "name": "default",
                "internal_port": 27017,
                "prefix": "/custom-map",
                "kind": "tcp",
                "tunnel_enabled": True,
                "tunnel_name": "shared-gw",
            }
        ],
    }
    created = client.post(
        "/api/services", json=body, headers=auth_headers(("vindegis-admin",))
    )
    assert created.status_code == 201, created.text

    allowed = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-shared-gw-tunnel")),
    )
    assert allowed.status_code == 200, allowed.text
    assert 'TUNNEL_SERVICES: "shared-gw=27017"' in allowed.text

    wrong = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-custom-map-tunnel")),
    )
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["code"] == "no_client_services"


def http_payload(
    slug: str,
    port: int = 9200,
    *,
    tunnel: bool = False,
    allow_all: bool = False,
) -> dict:
    return {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "endpoints": [
            {
                "name": "default",
                "prefix": f"/{slug}",
                "kind": "http",
                "upstream": "http://backend:8080",
                "internal_port": port,
                "tunnel_enabled": tunnel,
                "roles": [] if allow_all else [f"svc-{slug}-read"],
                "allow_all_authenticated": allow_all,
            }
        ],
    }


def test_compose_lists_assigned_http_services(client, auth_headers):
    create_service(client, auth_headers, http_payload("elastic-client"))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer", "svc-elastic-client-read")),
    )

    assert response.status_code == 200, response.text
    body = response.text
    assert 'HTTP_SERVICES: "elastic-client=9200=/elastic-client"' in body
    assert 'GATEWAY_HTTP_URL: "https://gateway.test"' in body
    assert 'TUNNEL_SERVICES: ""' in body
    assert '127.0.0.1:9200:9200' in body


def test_compose_http_services_can_use_allow_all(client, auth_headers):
    create_service(client, auth_headers, http_payload("open-http", allow_all=True))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 200, response.text
    assert 'HTTP_SERVICES: "open-http=9200=/open-http"' in response.text


def test_compose_lists_both_transports_with_distinct_ports(client, auth_headers):
    create_service(
        client,
        auth_headers,
        http_payload("dual-client", port=9200, tunnel=True),
    )

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(
            (
                "vindegis-viewer",
                "svc-dual-client-read",
                "svc-dual-client-tunnel",
            )
        ),
    )

    assert response.status_code == 200, response.text
    body = response.text
    assert 'TUNNEL_SERVICES: "dual-client=9200"' in body
    assert 'HTTP_SERVICES: "dual-client=9201=/dual-client"' in body
    assert '127.0.0.1:9200:9200' in body
    assert '127.0.0.1:9201:9201' in body


def test_compose_requires_http_access(client, auth_headers):
    create_service(client, auth_headers, http_payload("private-http"))

    response = client.get(
        "/api/client/compose",
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_client_services"
