from sqlmodel import Session, select
from starlette.requests import Request

from app.config import get_settings
from app.db import get_engine
from app.middleware import PAYLOAD_TOO_LARGE, declared_length
from app.models.db import Service

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


def payload(slug, **overrides):
    body = {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "internal_port": 8080,
        "restart_policy": "unless-stopped",
        "enabled": True,
        "route": {
            "prefix": f"/{slug}",
            "kind": "http",
            "upstream": "http://backend:8080",
            "roles": [f"svc-{slug}-read"],
        },
    }
    body.update(overrides)
    return body


def set_limit(monkeypatch, value):
    monkeypatch.setenv("WEBAPP_MAX_BODY_BYTES", str(value))
    get_settings.cache_clear()


def request_with_headers(headers):
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/services",
        "headers": [(name.encode(), value.encode()) for name, value in headers],
    }
    return Request(scope)


def test_oversized_mutating_request_is_413_with_security_headers(client, auth_headers, monkeypatch):
    set_limit(monkeypatch, 512)
    body = payload("limit-rejected", description="x" * 4096)

    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 413
    assert response.json() == PAYLOAD_TOO_LARGE
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value
    assert response.headers["cache-control"] == "no-store"


def test_oversized_request_creates_no_service_row(client, auth_headers, monkeypatch):
    set_limit(monkeypatch, 512)
    body = payload("limit-no-row", description="x" * 4096)

    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 413

    with Session(get_engine()) as session:
        row = session.exec(select(Service).where(Service.slug == "limit-no-row")).first()
    assert row is None

    listed = client.get("/api/services", headers=auth_headers(("vindegis-viewer",)))
    assert listed.status_code == 200
    assert all(item["slug"] != "limit-no-row" for item in listed.json())


def test_normal_small_request_still_works(client, auth_headers, monkeypatch):
    set_limit(monkeypatch, 10_000)

    response = client.post(
        "/api/services",
        json=payload("limit-accepted"),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 201
    assert response.json()["slug"] == "limit-accepted"


def test_get_is_unaffected_by_the_limit(client, auth_headers, monkeypatch):
    set_limit(monkeypatch, 1)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/services", headers=auth_headers(("vindegis-viewer",))).status_code == 200


def test_missing_or_invalid_content_length_is_allowed():
    assert declared_length(request_with_headers([])) is None
    assert declared_length(request_with_headers([("content-length", "not-a-number")])) is None
    assert declared_length(request_with_headers([("content-length", "-1")])) is None
    assert declared_length(request_with_headers([("content-length", "2048")])) == 2048
