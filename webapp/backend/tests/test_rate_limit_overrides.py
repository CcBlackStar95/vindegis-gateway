import pytest
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.db import get_engine
from app.models.db import Endpoint, Service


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


def route_body(prefix, **overrides):
    body = {
        "prefix": prefix,
        "kind": "http",
        "upstream": "http://backend:8080",
        "roles": [f"svc-{prefix.strip('/').split('/')[0]}-read"],
    }
    body.update(overrides)
    return body


def payload(slug, route=None, endpoints=None, **overrides):
    body = {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "restart_policy": "unless-stopped",
        "enabled": True,
    }
    body.update(overrides)
    if endpoints is not None:
        body["endpoints"] = endpoints
    if route is not None:
        body["route"] = route
    return body


def endpoint(name, prefix, port, **overrides):
    body = {
        "name": name,
        "prefix": prefix,
        "kind": "http",
        "upstream": "http://backend:8080",
        "internal_port": port,
        "roles": [f"svc-{prefix.strip('/').split('/')[0]}-read"],
    }
    body.update(overrides)
    return body


def create(client, auth_headers, body):
    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201, response.text
    return response.json()


def render_created(service_id):
    from app.services.routes import render_document

    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == service_id)
            .options(selectinload(Service.endpoints))
        ).one()
        return {item["name"]: item for item in render_document([service])}


def test_legacy_route_rate_limit_create_get_and_render(client, auth_headers):
    created = create(
        client,
        auth_headers,
        payload(
            "rl-legacy",
            route=route_body(
                "/rl-legacy",
                rate_limit_rps=5,
                rate_limit_burst=10,
            ),
            internal_port=8080,
        ),
    )

    assert created["route"]["rate_limit_rps"] == 5
    assert created["route"]["rate_limit_burst"] == 10
    assert created["endpoints"][0]["rate_limit_rps"] == 5
    assert created["endpoints"][0]["rate_limit_burst"] == 10
    assert created["version"] == 1

    detail = client.get(
        f"/api/services/{created['id']}", headers=auth_headers(("vindegis-viewer",))
    )
    assert detail.status_code == 200
    fetched = detail.json()
    assert fetched["route"]["rate_limit_rps"] == 5
    assert fetched["route"]["rate_limit_burst"] == 10
    assert fetched["endpoints"][0]["rate_limit_burst"] == 10

    rendered = render_created(created["id"])["rl-legacy"]
    assert rendered["rate_limit_rps"] == 5
    assert rendered["rate_limit_burst"] == 10


def test_endpoint_rate_limits_create_render_and_zero_disables(client, auth_headers):
    slug = "rl-endpoints"
    created = create(
        client,
        auth_headers,
        payload(
            slug,
            endpoints=[
                endpoint(
                    "default",
                    f"/{slug}/main",
                    9000,
                    rate_limit_rps=5,
                    rate_limit_burst=10,
                ),
                endpoint("console", f"/{slug}/console", 9001, rate_limit_rps=0),
            ],
        ),
    )

    assert created["route"]["rate_limit_rps"] == 5
    assert created["route"]["rate_limit_burst"] == 10
    assert created["endpoints"][0]["rate_limit_burst"] == 10
    assert created["endpoints"][1]["rate_limit_rps"] == 0
    assert created["endpoints"][1]["rate_limit_burst"] is None

    rendered = render_created(created["id"])
    assert rendered[slug]["rate_limit_rps"] == 5
    assert rendered[slug]["rate_limit_burst"] == 10
    assert rendered[f"{slug}-console"]["rate_limit_rps"] == 0
    assert "rate_limit_burst" not in rendered[f"{slug}-console"]


@pytest.mark.parametrize(
    ("route_overrides", "field"),
    [
        ({"rate_limit_burst": 10}, "route.rate_limit_burst"),
        ({"rate_limit_rps": 5, "rate_limit_burst": 4}, "route.rate_limit_burst"),
        ({"rate_limit_rps": 0, "rate_limit_burst": 1}, "route.rate_limit_burst"),
        ({"rate_limit_rps": -1}, "route.rate_limit_rps"),
        ({"rate_limit_rps": 5, "rate_limit_burst": 0}, "route.rate_limit_burst"),
        ({"rate_limit_burst": -1}, "route.rate_limit_burst"),
    ],
)
def test_legacy_route_rate_limit_validation(client, auth_headers, route_overrides, field):
    slug = f"rl-bad-{abs(hash((tuple(route_overrides.items()), field))) % 100000}"
    response = client.post(
        "/api/services",
        json=payload(
            slug,
            route=route_body(f"/{slug}", **route_overrides),
            internal_port=8080,
        ),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == field


@pytest.mark.parametrize(
    ("index", "overrides", "field"),
    [
        (0, {"rate_limit_burst": 10}, "endpoints.0.rate_limit_burst"),
        (0, {"rate_limit_rps": 5, "rate_limit_burst": 4}, "endpoints.0.rate_limit_burst"),
        (1, {"rate_limit_rps": 0, "rate_limit_burst": 1}, "endpoints.1.rate_limit_burst"),
        (1, {"rate_limit_rps": -1}, "endpoints.1.rate_limit_rps"),
    ],
)
def test_endpoint_rate_limit_validation_field_prefixes(
    client, auth_headers, index, overrides, field
):
    slug = f"rl-ep-bad-{index}-{abs(hash((tuple(overrides.items()), field))) % 100000}"
    endpoints = [
        endpoint("default", f"/{slug}/main", 9000),
        endpoint("console", f"/{slug}/console", 9001),
    ]
    endpoints[index].update(overrides)
    response = client.post(
        "/api/services",
        json=payload(slug, endpoints=endpoints),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == field


def test_endpoint_rate_limit_update_persists_and_bumps_version(client, auth_headers):
    slug = "rl-update"
    created = create(
        client,
        auth_headers,
        payload(
            slug,
            endpoints=[
                endpoint(
                    "default",
                    f"/{slug}/main",
                    9000,
                    rate_limit_rps=5,
                    rate_limit_burst=10,
                ),
                endpoint("console", f"/{slug}/console", 9001),
            ],
        ),
    )

    updated = client.patch(
        f"/api/services/{created['id']}",
        json={
            "version": 1,
            "endpoints": [
                endpoint(
                    "default",
                    f"/{slug}/main",
                    9000,
                    rate_limit_rps=20,
                    rate_limit_burst=25,
                ),
                endpoint("console", f"/{slug}/console", 9001, rate_limit_rps=0),
            ],
        },
        headers=auth_headers(("vindegis-admin",)),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["version"] == 2
    assert body["route"]["rate_limit_rps"] == 20
    assert body["route"]["rate_limit_burst"] == 25
    assert body["endpoints"][1]["rate_limit_rps"] == 0
    assert body["endpoints"][1]["rate_limit_burst"] is None

    with Session(get_engine()) as session:
        rows = {
            row.name: row
            for row in session.exec(
                select(Endpoint).where(Endpoint.service_id == created["id"])
            ).all()
        }
    assert rows["default"].rate_limit_rps == 20
    assert rows["default"].rate_limit_burst == 25
    assert rows["console"].rate_limit_rps == 0
    assert rows["console"].rate_limit_burst is None

    detail = client.get(
        f"/api/services/{created['id']}", headers=auth_headers(("vindegis-viewer",))
    )
    assert detail.status_code == 200
    fetched = detail.json()
    assert fetched["version"] == 2
    assert fetched["endpoints"][0]["rate_limit_rps"] == 20
    assert fetched["endpoints"][1]["rate_limit_rps"] == 0


def test_legacy_route_update_syncs_rate_limits_to_default_endpoint(client, auth_headers):
    slug = "rl-legacy-update"
    created = create(
        client,
        auth_headers,
        payload(
            slug,
            route=route_body(f"/{slug}"),
            internal_port=8080,
        ),
    )
    assert created["route"]["rate_limit_rps"] is None
    assert created["route"]["rate_limit_burst"] is None

    updated = client.patch(
        f"/api/services/{created['id']}",
        json={
            "version": 1,
            "route": route_body(
                f"/{slug}",
                rate_limit_rps=7,
                rate_limit_burst=9,
            ),
        },
        headers=auth_headers(("vindegis-admin",)),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["version"] == 2
    assert body["route"]["rate_limit_rps"] == 7
    assert body["route"]["rate_limit_burst"] == 9
    assert body["endpoints"][0]["rate_limit_rps"] == 7
    assert body["endpoints"][0]["rate_limit_burst"] == 9

    with Session(get_engine()) as session:
        default = session.exec(
            select(Endpoint).where(
                Endpoint.service_id == created["id"],
                Endpoint.name == "default",
            )
        ).one()
    assert default.rate_limit_rps == 7
    assert default.rate_limit_burst == 9
