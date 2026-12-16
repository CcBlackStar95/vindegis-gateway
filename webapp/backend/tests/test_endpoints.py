import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.db import get_engine
from app.models.db import Endpoint, Service


@pytest.fixture(autouse=True)
def cleanup_created_services(client):
    """Keep the session-scoped test database clean for later test modules."""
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


def multi_payload(slug, endpoints, **overrides):
    body = {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "restart_policy": "unless-stopped",
        "enabled": True,
    }
    body.update(overrides)
    body["endpoints"] = endpoints
    return body


def minio_endpoints(slug, *, tunnel=False, console_name="console"):
    default = endpoint(
        "default",
        f"/{slug}/s3",
        9000,
        kind="s3",
        upstream=None,
        s3={"endpoint": "http://minio:9000", "bucket": "assets"},
        tunnel_enabled=tunnel,
    )
    console = endpoint(
        console_name,
        f"/{slug}/console",
        9001,
        ws_upstream="http://minio:9001",
        tunnel_enabled=tunnel,
    )
    return [default, console]


def create_service(client, auth_headers, payload):
    response = client.post(
        "/api/services",
        json=payload,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_multi_endpoint_create_and_get(client, auth_headers):
    body = create_service(
        client,
        auth_headers,
        multi_payload("multi-api", minio_endpoints("multi-api")),
    )

    assert body["internal_port"] == 9000
    assert body["tunnel_enabled"] is False
    assert body["route"]["prefix"] == "/multi-api/s3"
    assert body["route"]["kind"] == "s3"
    assert body["service_roles"] == ["svc-multi-api-read", "svc-multi-api-write"]
    assert [item["name"] for item in body["endpoints"]] == ["default", "console"]
    assert [item["internal_port"] for item in body["endpoints"]] == [9000, 9001]
    assert all(item["id"] for item in body["endpoints"])
    assert body["endpoints"][1]["ws_upstream"] == "http://minio:9001"

    detail = client.get(
        f"/api/services/{body['id']}", headers=auth_headers(("vindegis-viewer",))
    )
    assert detail.status_code == 200
    fetched = detail.json()
    assert [item["name"] for item in fetched["endpoints"]] == ["default", "console"]
    assert fetched["route"]["prefix"] == "/multi-api/s3"

    with Session(get_engine()) as session:
        rows = session.exec(
            select(Endpoint).where(Endpoint.service_id == body["id"])
        ).all()
    assert {(row.name, row.internal_port, row.prefix) for row in rows} == {
        ("default", 9000, "/multi-api/s3"),
        ("console", 9001, "/multi-api/console"),
    }


def test_render_document_emits_a_route_per_endpoint(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-render", minio_endpoints("multi-render")),
    )
    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        document = render_document([service])

    routes = {item["name"]: item for item in document}
    assert set(routes) == {"multi-render", "multi-render-console"}
    assert routes["multi-render"]["prefix"] == "/multi-render/s3"
    assert routes["multi-render"]["s3"]["bucket"] == "assets"
    assert routes["multi-render-console"]["prefix"] == "/multi-render/console"
    assert routes["multi-render-console"]["ws_upstream"] == "http://minio:9001"



def test_tcp_endpoint_is_tunnel_only(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload(
            "tcp-db",
            [endpoint("default", "/tcp-db", 27017, kind="tcp", upstream=None,
                      ws_upstream=None, roles=[], tunnel_enabled=True)],
        ),
    )
    assert created["route"]["kind"] == "tcp"
    assert created["route"]["upstream"] is None
    assert created["tunnel_enabled"] is True
    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        assert render_document([service]) == []


def test_s3_direct_credentials_are_encrypted_and_rendered(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload(
            "direct-s3",
            [endpoint(
                "default", "/direct-s3", 9000, kind="s3", upstream=None,
                allow_all_authenticated=True, roles=[],
                s3={"endpoint": "http://minio:9000", "bucket": "assets",
                    "signing": True, "access_key": "AKIATEST",
                    "secret_key": "topsecret"},
            )],
        ),
    )
    assert created["route"]["s3"]["access_key"] == "AKIATEST"
    assert created["route"]["s3"]["secret_key_set"] is True
    assert "secret_key" not in created["route"]["s3"]
    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        endpoint_row = service.endpoints[0]
        assert endpoint_row.s3_secret_key_enc
        assert "topsecret" not in endpoint_row.s3_secret_key_enc
        document = render_document([service])
    assert document[0]["s3"]["access_key"] == "AKIATEST"
    assert document[0]["s3"]["secret_key"] == "topsecret"
def test_s3_secret_is_kept_when_edit_leaves_it_blank(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload(
            "keep-s3",
            [endpoint(
                "default", "/keep-s3", 9000, kind="s3", upstream=None,
                allow_all_authenticated=True, roles=[],
                s3={"endpoint": "http://minio:9000", "bucket": "assets",
                    "signing": True, "access_key": "AKIATEST",
                    "secret_key": "topsecret"},
            )],
        ),
    )
    updated = multi_payload(
        "keep-s3",
        [endpoint(
            "default", "/keep-s3", 9000, kind="s3", upstream=None,
            allow_all_authenticated=True, roles=[],
            s3={"endpoint": "http://minio:9000", "bucket": "assets2",
                "signing": True, "access_key": "AKIATEST"},
        )],
    )
    updated["version"] = created["version"]
    response = client.patch(
        f"/api/services/{created['id']}", json=updated,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 200, response.text
    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        document = render_document([service])
    assert document[0]["s3"]["bucket"] == "assets2"
    assert document[0]["s3"]["secret_key"] == "topsecret"


def test_compose_exposes_all_endpoint_ports(client, auth_headers):
    from app.config import Settings
    from app.services.compose import render_compose

    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-compose", minio_endpoints("multi-compose")),
    )
    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        document = render_compose(
            service,
            Settings(
                _env_file=None,
                service_network="test-services",
                service_root="unused",
            ),
        )
    assert document["services"]["multi-compose"]["expose"] == ["9000", "9001"]


def test_tunnel_map_has_an_entry_per_tunnel_endpoint(client, auth_headers):
    from app.services import tunnel as tunnel_service

    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-tunnel", minio_endpoints("multi-tunnel", tunnel=True)),
    )
    assert created["service_roles"] == [
        "svc-multi-tunnel-read",
        "svc-multi-tunnel-write",
        "svc-multi-tunnel-tunnel",
        "svc-multi-tunnel-console-tunnel",
    ]

    with Session(get_engine()) as session:
        document = tunnel_service.render(session)

    assert document["services"] == {
        "multi-tunnel": {"host": "multi-tunnel", "port": 9000},
        "multi-tunnel-console": {"host": "multi-tunnel", "port": 9001},
    }


def test_endpoint_update_can_add_and_remove_endpoints(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-update", minio_endpoints("multi-update")),
    )

    with_extra = client.patch(
        f"/api/services/{created['id']}",
        json={
            "version": 1,
            "endpoints": [
                *minio_endpoints("multi-update"),
                endpoint("admin", "/multi-update/admin", 9002),
            ],
        },
        headers=admin,
    )
    assert with_extra.status_code == 200, with_extra.text
    body = with_extra.json()
    assert body["version"] == 2
    assert [item["name"] for item in body["endpoints"]] == [
        "default",
        "admin",
        "console",
    ]
    assert body["internal_port"] == 9000
    assert body["route"]["prefix"] == "/multi-update/s3"

    without_extra = client.patch(
        f"/api/services/{created['id']}",
        json={
            "version": 2,
            "endpoints": minio_endpoints("multi-update"),
        },
        headers=admin,
    )
    assert without_extra.status_code == 200, without_extra.text
    body = without_extra.json()
    assert body["version"] == 3
    assert [item["name"] for item in body["endpoints"]] == ["default", "console"]

    with Session(get_engine()) as session:
        rows = session.exec(
            select(Endpoint).where(Endpoint.service_id == created["id"])
        ).all()
    assert {row.name for row in rows} == {"default", "console"}


def test_legacy_update_only_touches_the_default_endpoint(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-legacy", minio_endpoints("multi-legacy")),
    )

    updated = client.patch(
        f"/api/services/{created['id']}",
        json={"version": 1, "internal_port": 9005, "tunnel_enabled": True},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["version"] == 2
    assert body["internal_port"] == 9005
    assert body["tunnel_enabled"] is True
    assert body["endpoints"][0]["internal_port"] == 9005
    assert body["endpoints"][0]["tunnel_name"] == "multi-legacy"
    assert body["endpoints"][1]["internal_port"] == 9001
    assert body["endpoints"][1]["tunnel_name"] is None
    assert body["route"]["prefix"] == "/multi-legacy/s3"


def test_legacy_payload_still_creates_a_default_endpoint(client, auth_headers):
    response = client.post(
        "/api/services",
        json={
            "slug": "multi-legacy-create",
            "name": "Legacy",
            "image": "nginx:1.27",
            "internal_port": 8080,
            "route": {
                "prefix": "/multi-legacy-create",
                "kind": "http",
                "upstream": "http://backend:8080",
                "roles": ["svc-multi-legacy-create-read"],
            },
        },
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["endpoints"] == [
        {
            **body["route"],
            "id": body["endpoints"][0]["id"],
            "name": "default",
            "internal_port": 8080,
            "tunnel_enabled": False,
            "tunnel_name": None,
            "tunnel_host": None,
        }
    ]


def _validation_case(slug, kind):
    base = multi_payload(slug, [])
    if kind == "missing-default":
        base["endpoints"] = [endpoint("console", f"/{slug}/console", 9001)]
    elif kind == "duplicate-name":
        base["endpoints"] = [
            endpoint("default", f"/{slug}/a", 9000),
            endpoint("default", f"/{slug}/b", 9001),
        ]
    elif kind == "duplicate-prefix":
        base["endpoints"] = [
            endpoint("default", f"/{slug}", 9000),
            endpoint("console", f"/{slug}", 9001),
        ]
    elif kind == "duplicate-tunnel":
        base["endpoints"] = [
            endpoint(
                "default",
                f"/{slug}/a",
                9000,
                tunnel_enabled=True,
                tunnel_name="shared-tunnel",
            ),
            endpoint(
                "console",
                f"/{slug}/b",
                9001,
                tunnel_enabled=True,
                tunnel_name="shared-tunnel",
            ),
        ]
    elif kind == "legacy-conflict":
        base["endpoints"] = [endpoint("default", f"/{slug}", 9000)]
        base["internal_port"] = 9000
        base["route"] = {
            "prefix": f"/{slug}-legacy",
            "kind": "http",
            "upstream": "http://backend:8080",
            "roles": [f"svc-{slug}-read"],
        }
    elif kind == "invalid-port":
        base["endpoints"] = [endpoint("default", f"/{slug}", 70000)]
    elif kind == "invalid-name":
        base["endpoints"] = [endpoint("Bad_Name", f"/{slug}", 9000)]
    elif kind == "invalid-tunnel":
        base["endpoints"] = [
            endpoint(
                "default",
                f"/{slug}",
                9000,
                tunnel_enabled=True,
                tunnel_name="Bad_Tunnel",
            )
        ]
    return base


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        ("missing-default", "endpoints"),
        ("duplicate-name", "endpoints.1.name"),
        ("duplicate-prefix", "endpoints.1.prefix"),
        ("duplicate-tunnel", "endpoints.1.tunnel_name"),
        ("legacy-conflict", "endpoints"),
        ("invalid-port", "endpoints.0.internal_port"),
        ("invalid-name", "endpoints.0.name"),
        ("invalid-tunnel", "endpoints.0.tunnel_name"),
    ],
)
def test_endpoint_validation_fields(client, auth_headers, kind, field):
    slug = f"multi-bad-{kind}"
    response = client.post(
        "/api/services",
        json=_validation_case(slug, kind),
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == field

def test_update_rejects_combining_endpoints_with_legacy_fields(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-conflict", minio_endpoints("multi-conflict")),
    )

    response = client.patch(
        f"/api/services/{created['id']}",
        json={
            "version": 1,
            "internal_port": 9005,
            "endpoints": minio_endpoints("multi-conflict"),
        },
        headers=admin,
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == "endpoints"


class StubKeycloak:
    def __init__(self):
        self.assigned = []

    def get_user_roles(self, user_id):
        return {"service_roles": [], "panel_roles": []}

    def set_service_roles(self, user_id, roles, *, allowed_roles=None):
        self.assigned = list(roles)
        return {
            "service_roles": sorted(roles),
            "panel_roles": [],
            "added": [],
            "removed": [],
        }


def test_users_available_services_expose_all_tunnel_roles(client, auth_headers):
    from app.main import app
    from app.services.keycloak import get_keycloak_admin

    created = create_service(
        client,
        auth_headers,
        multi_payload("multi-roles", minio_endpoints("multi-roles", tunnel=True)),
    )
    stub = StubKeycloak()
    app.dependency_overrides[get_keycloak_admin] = lambda: stub
    try:
        response = client.get(
            "/api/users/user-viewer/roles",
            headers=auth_headers(("vindegis-admin",)),
        )
        assert response.status_code == 200
        available = {
            item["slug"]: item for item in response.json()["available_services"]
        }
        service = available["multi-roles"]
        assert service["tunnel_role"] == "svc-multi-roles-tunnel"
        assert service["tunnel_roles"] == [
            "svc-multi-roles-tunnel",
            "svc-multi-roles-console-tunnel",
        ]

        assigned = client.put(
            "/api/users/user-viewer/roles",
            json={"roles": ["svc-multi-roles-console-tunnel"]},
            headers=auth_headers(("vindegis-admin",)),
        )
        assert assigned.status_code == 200, assigned.text
        assert assigned.json()["service_roles"] == [
            "svc-multi-roles-console-tunnel"
        ]
        assert stub.assigned == ["svc-multi-roles-console-tunnel"]
    finally:
        app.dependency_overrides.pop(get_keycloak_admin, None)

    assert created["service_roles"] == [
        "svc-multi-roles-read",
        "svc-multi-roles-write",
        "svc-multi-roles-tunnel",
        "svc-multi-roles-console-tunnel",
    ]


def test_tunnel_roles_are_exposed_only_for_tunnel_enabled_endpoints(client, auth_headers):
    from app.main import app
    from app.services.keycloak import get_keycloak_admin

    slug = "multi-mixed"
    created = create_service(
        client,
        auth_headers,
        multi_payload(
            slug,
            [
                endpoint("default", f"/{slug}/main", 9000, tunnel_enabled=True),
                endpoint("console", f"/{slug}/console", 9001),
            ],
        ),
    )

    assert "svc-multi-mixed-tunnel" in created["service_roles"]
    assert "svc-multi-mixed-console-tunnel" not in created["service_roles"]

    stub = StubKeycloak()
    app.dependency_overrides[get_keycloak_admin] = lambda: stub
    try:
        response = client.get(
            "/api/users/user-viewer/roles",
            headers=auth_headers(("vindegis-admin",)),
        )
        assert response.status_code == 200
        available = {
            item["slug"]: item for item in response.json()["available_services"]
        }
        service = available[slug]
        assert service["tunnel_role"] == "svc-multi-mixed-tunnel"
        assert service["tunnel_roles"] == ["svc-multi-mixed-tunnel"]
    finally:
        app.dependency_overrides.pop(get_keycloak_admin, None)


def test_migration_0005_to_0006_copies_every_service(tmp_path, monkeypatch):
    from alembic import command

    from app.config import get_settings
    from app.db import alembic_config

    database = tmp_path / "endpoints-migration.db"
    url = f"sqlite:///{database.as_posix()}"
    monkeypatch.setenv("WEBAPP_DB_URL", url)
    get_settings.cache_clear()
    config = alembic_config()

    try:
        command.upgrade(config, "0005_app_subpath")
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO service (
                        slug, name, description, image, internal_port, volumes,
                        command, healthcheck, advanced_yaml, restart_policy,
                        enabled, tunnel_enabled, prefix, kind, upstream,
                        ws_upstream, strip_prefix, app_subpath, login, profile,
                        roles, write_roles, allow_all_authenticated,
                        s3_endpoint, s3_bucket, s3_signing, s3_region,
                        s3_access_key_env, s3_secret_key_env, version,
                        created_at, updated_at
                    ) VALUES (
                        :slug, :name, NULL, 'nginx:1.27', :port, '[]',
                        NULL, NULL, NULL, 'unless-stopped',
                        1, :tunnel, :prefix, :kind, :upstream,
                        NULL, 0, :subpath, 0, NULL,
                        '[]', '[]', 0,
                        :s3_endpoint, :s3_bucket, 0, NULL,
                        NULL, NULL, 1,
                        '2026-12-03 00:00:00', '2026-12-03 00:00:00'
                    )
                    """
                ),
                [
                    {
                        "slug": "mig-tunnel",
                        "name": "Tunnel",
                        "port": 9100,
                        "tunnel": 1,
                        "prefix": "/mig-tunnel",
                        "kind": "http",
                        "upstream": "http://backend:8080",
                        "subpath": 1,
                        "s3_endpoint": None,
                        "s3_bucket": None,
                    },
                    {
                        "slug": "mig-plain",
                        "name": "Plain",
                        "port": 9200,
                        "tunnel": 0,
                        "prefix": "/mig-plain",
                        "kind": "ws",
                        "upstream": None,
                        "subpath": 0,
                        "s3_endpoint": None,
                        "s3_bucket": None,
                    },
                    {
                        "slug": "mig-s3",
                        "name": "S3",
                        "port": 9300,
                        "tunnel": 0,
                        "prefix": "/mig-s3",
                        "kind": "s3",
                        "upstream": None,
                        "subpath": 0,
                        "s3_endpoint": "http://minio:9000",
                        "s3_bucket": "assets",
                    },
                ],
            )

        command.upgrade(config, "head")
        inspector = inspect(engine)
        for table in ("service", "endpoint"):
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert {"rate_limit_rps", "rate_limit_burst"} <= columns
        with engine.connect() as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT name, internal_port, tunnel_name, prefix, kind, "
                        "app_subpath, s3_bucket FROM endpoint ORDER BY service_id"
                    )
                )
                .mappings()
                .all()
            )

        assert [row["name"] for row in rows] == ["default", "default", "default"]
        assert [row["internal_port"] for row in rows] == [9100, 9200, 9300]
        assert [row["tunnel_name"] for row in rows] == ["mig-tunnel", None, None]
        assert [row["prefix"] for row in rows] == ["/mig-tunnel", "/mig-plain", "/mig-s3"]
        assert [row["kind"] for row in rows] == ["http", "ws", "s3"]
        assert rows[0]["app_subpath"] == 1
        assert rows[2]["s3_bucket"] == "assets"

        command.downgrade(config, "0005_app_subpath")
        assert "endpoint" not in inspect(engine).get_table_names()
        engine.dispose()
    finally:
        get_settings.cache_clear()


def test_s3_virtual_host_round_trips_through_api_and_render(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload(
            "virtual-s3",
            [endpoint(
                "default", "/virtual-s3", 9000, kind="s3", upstream=None,
                allow_all_authenticated=True, roles=[],
                s3={"endpoint": "http://minio:9000", "bucket": "assets",
                    "signing": False, "virtual_host": True},
            )],
        ),
    )

    assert created["route"]["s3"]["virtual_host"] is True
    fetched = client.get(
        f"/api/services/{created['id']}", headers=auth_headers(("vindegis-viewer",))
    ).json()
    assert fetched["route"]["s3"]["virtual_host"] is True

    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        document = render_document([service])
    assert document[0]["s3"]["virtual_host"] is True


def test_s3_presigned_flags_round_trip_through_api_and_render(client, auth_headers):
    from app.services.routes import render_document

    created = create_service(
        client,
        auth_headers,
        multi_payload(
            "presigned-s3",
            [endpoint(
                "default", "/presigned-s3", 9000, kind="s3", upstream=None,
                allow_all_authenticated=True, roles=[],
                s3={"endpoint": "http://minio:9000", "bucket": "assets",
                    "signing": False, "presigned": True,
                    "presigned_passthrough": True},
            )],
        ),
    )

    assert created["route"]["s3"]["presigned"] is True
    assert created["route"]["s3"]["presigned_passthrough"] is True
    fetched = client.get(
        f"/api/services/{created['id']}", headers=auth_headers(("vindegis-viewer",))
    ).json()
    assert fetched["route"]["s3"]["presigned"] is True
    assert fetched["route"]["s3"]["presigned_passthrough"] is True

    with Session(get_engine()) as session:
        service = session.exec(
            select(Service)
            .where(Service.id == created["id"])
            .options(selectinload(Service.endpoints))
        ).one()
        document = render_document([service])
    assert document[0]["s3"]["presigned"] is True
    assert document[0]["s3"]["presigned_passthrough"] is True
