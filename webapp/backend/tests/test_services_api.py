import json

from sqlmodel import Session, select

from app.db import get_engine
from app.models.db import EnvVar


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
    route = overrides.pop("route", None)
    body.update(overrides)
    if route is not None:
        body["route"] = route
    return body


def test_create_get_and_list_service(client, auth_headers):
    created = client.post(
        "/api/services",
        json=payload("http-demo"),
        headers=auth_headers(("vindegis-admin",)),
    )
    assert created.status_code == 201
    body = created.json()
    assert body["slug"] == "http-demo"
    assert body["container_name"] == "vindegis-http-demo"
    assert body["route"]["prefix"] == "/http-demo"
    assert body["service_roles"] == ["svc-http-demo-read", "svc-http-demo-write"]
    assert body["version"] == 1
    assert body["env"] == []

    detail = client.get(f"/api/services/{body['id']}", headers=auth_headers(("vindegis-viewer",)))
    assert detail.status_code == 200
    assert detail.json()["name"] == "Service http-demo"

    listed = client.get("/api/services", headers=auth_headers(("vindegis-viewer",)))
    assert listed.status_code == 200
    assert any(item["id"] == body["id"] for item in listed.json())


def test_create_unmanaged_service_reports_no_container(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    response = client.post(
        "/api/services",
        json=payload("unmanaged-demo", image=""),
        headers=admin,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["image"] == ""
    assert body["managed"] is False
    assert body["container_name"] is None
    assert body["deploy_path"] is None

    listed = client.get("/api/services", headers=admin).json()
    item = next(entry for entry in listed if entry["id"] == body["id"])
    assert item["managed"] is False


def test_create_managed_service_reports_managed(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    response = client.post("/api/services", json=payload("managed-demo"), headers=admin)

    assert response.status_code == 201
    body = response.json()
    assert body["managed"] is True
    assert body["container_name"] == "vindegis-managed-demo"
    assert body["deploy_path"].endswith("managed-demo")


def test_update_image_switches_managed_state(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("toggle-demo"), headers=admin).json()

    unmanaged = client.patch(
        f"/api/services/{created['id']}",
        json={"version": 1, "image": "   "},
        headers=admin,
    )
    assert unmanaged.status_code == 200
    body = unmanaged.json()
    assert body["image"] == ""
    assert body["managed"] is False
    assert body["container_name"] is None
    assert body["deploy_path"] is None


def test_viewer_cannot_create_service(client, auth_headers):
    response = client.post(
        "/api/services",
        json=payload("viewer-denied"),
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 403


def test_duplicate_slug_and_prefix(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    assert client.post("/api/services", json=payload("dup-one"), headers=admin).status_code == 201

    same_slug = client.post(
        "/api/services",
        json=payload("dup-one", route={
            "prefix": "/dup-other",
            "kind": "http",
            "upstream": "http://backend:8080",
            "roles": ["svc-dup-one-read"],
        }),
        headers=admin,
    )
    assert same_slug.status_code == 409
    assert same_slug.json()["detail"]["code"] == "slug_taken"

    same_prefix = client.post(
        "/api/services",
        json=payload("dup-two", route={
            "prefix": "/dup-one",
            "kind": "http",
            "upstream": "http://backend:8080",
            "roles": ["svc-dup-two-read"],
        }),
        headers=admin,
    )
    assert same_prefix.status_code == 409
    assert same_prefix.json()["detail"]["code"] == "prefix_taken"


def test_patch_version_check_and_route_update(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("patch-demo"), headers=admin).json()
    service_id = created["id"]

    stale = client.patch(
        f"/api/services/{service_id}",
        json={"version": 99, "name": "stale"},
        headers=admin,
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "version_conflict"

    updated = client.patch(
        f"/api/services/{service_id}",
        json={
            "version": 1,
            "name": "Updated",
            "route": {
                "prefix": "/patch-renamed",
                "kind": "ws",
                "upstream": "http://backend:8080",
                "ws_upstream": "http://wsbackend:8080",
                "roles": ["svc-patch-demo-read"],
            },
        },
        headers=admin,
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["version"] == 2
    assert body["name"] == "Updated"
    assert body["route"]["kind"] == "ws"
    assert body["route"]["profile"] == "stream"
    assert body["route"]["prefix"] == "/patch-renamed"


def test_env_replacement_encrypts_and_masks(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("env-demo"), headers=admin).json()
    service_id = created["id"]

    response = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": "super-secret", "is_secret": True},
                {"key": "MODE", "value": "prod", "is_secret": False},
            ]
        },
        headers=admin,
    )
    assert response.status_code == 200
    detail = response.json()
    values = {item["key"]: item for item in detail["env"]}
    assert values["API_TOKEN"]["value"] is None
    assert values["API_TOKEN"]["is_secret"] is True
    assert values["MODE"]["value"] == "prod"
    assert detail["version"] == 2

    with Session(get_engine()) as session:
        rows = session.exec(select(EnvVar).where(EnvVar.service_id == service_id)).all()
    token_row = next(row for row in rows if row.key == "API_TOKEN")
    assert token_row.value_encrypted != "super-secret"
    assert "super-secret" not in token_row.value_encrypted

    replaced = client.put(
        f"/api/services/{service_id}/env",
        json={"vars": [{"key": "MODE", "value": "dev", "is_secret": False}]},
        headers=admin,
    )
    assert replaced.status_code == 200
    keys = [item["key"] for item in replaced.json()["env"]]
    assert keys == ["MODE"]


def test_env_replacement_keeps_existing_secret_value(client, auth_headers):
    from app.services import secrets

    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("env-keep"), headers=admin).json()
    service_id = created["id"]

    first = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": "super-secret", "is_secret": True},
                {"key": "MODE", "value": "prod", "is_secret": False},
            ]
        },
        headers=admin,
    )
    assert first.status_code == 200
    assert first.json()["version"] == 2

    with Session(get_engine()) as session:
        rows = session.exec(select(EnvVar).where(EnvVar.service_id == service_id)).all()
    original = next(row for row in rows if row.key == "API_TOKEN")
    original_ciphertext = original.value_encrypted

    kept = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": None, "is_secret": True},
                {"key": "MODE", "value": "dev", "is_secret": False},
            ]
        },
        headers=admin,
    )
    assert kept.status_code == 200
    body = kept.json()
    assert body["version"] == 3
    values = {item["key"]: item for item in body["env"]}
    assert values["API_TOKEN"]["value"] is None
    assert values["API_TOKEN"]["is_secret"] is True
    assert values["MODE"]["value"] == "dev"

    with Session(get_engine()) as session:
        rows = session.exec(select(EnvVar).where(EnvVar.service_id == service_id)).all()
    token_row = next(row for row in rows if row.key == "API_TOKEN")
    assert token_row.value_encrypted == original_ciphertext
    assert secrets.decrypt(token_row.value_encrypted) == "super-secret"


def test_env_replacement_rejects_null_value_for_new_or_plain_key(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("env-null"), headers=admin).json()
    service_id = created["id"]

    seeded = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": "super-secret", "is_secret": True},
                {"key": "MODE", "value": "prod", "is_secret": False},
            ]
        },
        headers=admin,
    )
    assert seeded.status_code == 200
    assert seeded.json()["version"] == 2

    cases = [
        [{"key": "FRESH_TOKEN", "value": None, "is_secret": True}],
        [{"key": "FRESH_PLAIN", "value": None, "is_secret": False}],
        [{"key": "MODE", "value": None, "is_secret": False}],
        [{"key": "API_TOKEN", "value": None, "is_secret": False}],
    ]
    for index, variables in enumerate(cases):
        response = client.put(
            f"/api/services/{service_id}/env",
            json={"vars": variables},
            headers=admin,
        )
        assert response.status_code == 422, index
        detail = response.json()["detail"]
        assert detail["code"] == "validation_error"
        assert detail["field"] == "vars[0].value"

    detail = client.get(f"/api/services/{service_id}", headers=admin)
    assert detail.status_code == 200
    body = detail.json()
    assert body["version"] == 2
    assert [item["key"] for item in body["env"]] == ["API_TOKEN", "MODE"]


def test_advanced_yaml_environment_is_extra_and_rejects_env_tab_key(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    advanced = "environment:\n  EXTRA_ONLY: from-yaml\n"
    created = client.post(
        "/api/services",
        json=payload("env-extra", advanced_yaml=advanced),
        headers=admin,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["advanced_yaml"] == advanced.strip()
    service_id = body["id"]

    conflict = client.put(
        f"/api/services/{service_id}/env",
        json={"vars": [{"key": "EXTRA_ONLY", "value": "from-tab", "is_secret": False}]},
        headers=admin,
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "env_key_conflict"
    assert detail["field"] == "vars"
    assert "EXTRA_ONLY" in detail["message"]
    assert detail["keys"] == ["EXTRA_ONLY"]

    with Session(get_engine()) as session:
        rows = session.exec(select(EnvVar).where(EnvVar.service_id == service_id)).all()
    assert rows == []

    detail_response = client.get(f"/api/services/{service_id}", headers=admin)
    unchanged = detail_response.json()
    assert unchanged["version"] == 1
    assert unchanged["advanced_yaml"] == advanced.strip()

    allowed = client.put(
        f"/api/services/{service_id}/env",
        json={"vars": [{"key": "OTHER_KEY", "value": "ok", "is_secret": False}]},
        headers=admin,
    )
    assert allowed.status_code == 200
    assert [item["key"] for item in allowed.json()["env"]] == ["OTHER_KEY"]


def test_advanced_yaml_environment_rejects_key_from_env_table(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("env-managed"), headers=admin).json()
    service_id = created["id"]

    seeded = client.put(
        f"/api/services/{service_id}/env",
        json={"vars": [{"key": "MODE", "value": "prod", "is_secret": False}]},
        headers=admin,
    )
    assert seeded.status_code == 200
    assert seeded.json()["version"] == 2

    conflict = client.patch(
        f"/api/services/{service_id}",
        json={
            "version": 2,
            "advanced_yaml": "environment:\n  MODE: dev\n  EXTRA_ONLY: keep\n",
        },
        headers=admin,
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "env_key_conflict"
    assert detail["field"] == "advanced_yaml.environment"
    assert detail["keys"] == ["MODE"]
    assert "MODE" in detail["message"]

    detail_response = client.get(f"/api/services/{service_id}", headers=admin)
    unchanged = detail_response.json()
    assert unchanged["version"] == 2
    assert unchanged["advanced_yaml"] is None
    assert [item["key"] for item in unchanged["env"]] == ["MODE"]


def test_delete_service_removes_env_rows(client, auth_headers, tmp_path):
    from app.main import app
    from app.services.deployer import get_deployer
    from app.services.gateway import get_gateway_manager

    class StubDeployer:
        def paths(self, service):
            directory = tmp_path / service.slug
            return directory / "compose.yaml", directory / ".env"

        def stop(self, service):
            return None

        def destroy(self, service):
            return None

    class StubManager:
        def apply(self, document):
            self.document = document

    deployer = StubDeployer()
    manager = StubManager()
    app.dependency_overrides[get_deployer] = lambda: deployer
    app.dependency_overrides[get_gateway_manager] = lambda: manager
    try:
        admin = auth_headers(("vindegis-admin",))
        created = client.post("/api/services", json=payload("delete-demo"), headers=admin).json()
        service_id = created["id"]
        client.put(
            f"/api/services/{service_id}/env",
            json={"vars": [{"key": "A", "value": "1", "is_secret": False}]},
            headers=admin,
        )

        deleted = client.delete(f"/api/services/{service_id}", headers=admin)
        assert deleted.status_code == 204
        assert all(item["name"] != "delete-demo" for item in manager.document)
        assert client.get(f"/api/services/{service_id}", headers=admin).status_code == 404
    finally:
        app.dependency_overrides.pop(get_deployer, None)
        app.dependency_overrides.pop(get_gateway_manager, None)

    with Session(get_engine()) as session:
        rows = session.exec(select(EnvVar).where(EnvVar.service_id == service_id)).all()
        assert rows == []


def test_create_service_rejects_ssrf_upstream(client, auth_headers):
    response = client.post(
        "/api/services",
        json=payload(
            "ssrf-demo",
            route={
                "prefix": "/ssrf-demo",
                "kind": "http",
                "upstream": "http://169.254.169.254:80",
                "roles": ["svc-ssrf-demo-read"],
            },
        ),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == "route.upstream"
    assert "loopback, link-local or metadata" in detail["message"]


def test_failed_create_is_audited(client, auth_headers):
    headers = auth_headers(("vindegis-admin",), sub="failed-create-user")
    response = client.post(
        "/api/services",
        json=payload(
            "bad-route",
            route={
                "prefix": "/bad-route",
                "kind": "ws",
                "ws_upstream": "http://wsbackend:8080",
            },
        ),
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "validation_error"

    audit = client.get(
        "/api/audit?actor=failed-create-user&action=service.create&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert audit.json()["items"][0]["target_id"] == "bad-route"


def test_env_validation_rejects_duplicates_and_newlines(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("env-bad"), headers=admin).json()

    duplicate = client.put(
        f"/api/services/{created['id']}/env",
        json={
            "vars": [
                {"key": "A", "value": "1", "is_secret": False},
                {"key": "A", "value": "2", "is_secret": False},
            ]
        },
        headers=admin,
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["detail"]["code"] == "validation_error"

    newline = client.put(
        f"/api/services/{created['id']}/env",
        json={"vars": [{"key": "A", "value": "x\ny", "is_secret": False}]},
        headers=admin,
    )
    assert newline.status_code == 422


def test_create_service_app_subpath_implies_strip_prefix(client, auth_headers):
    from app.models.db import Service
    from app.services.routes import render_document
    from sqlmodel import select

    admin = auth_headers(("vindegis-admin",))
    created = client.post(
        "/api/services",
        json=payload(
            "subpath-demo",
            route={
                "prefix": "/subpath-demo",
                "kind": "http",
                "upstream": "http://backend:8080",
                "roles": ["svc-subpath-demo-read"],
                "app_subpath": True,
                "strip_prefix": False,
            },
        ),
        headers=admin,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["route"]["app_subpath"] is True
    assert body["route"]["strip_prefix"] is True

    with Session(get_engine()) as session:
        service = session.get(Service, body["id"])
        document = render_document([service])
    route = next(item for item in document if item["name"] == "subpath-demo")
    assert route["app_subpath"] is True
    assert route["strip_prefix"] is True


def test_update_service_round_trips_app_subpath(client, auth_headers):
    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("subpath-update"), headers=admin).json()
    service_id = created["id"]

    enabled = client.patch(
        f"/api/services/{service_id}",
        json={
            "version": 1,
            "route": {
                "prefix": "/subpath-update",
                "kind": "http",
                "upstream": "http://backend:8080",
                "roles": ["svc-subpath-update-read"],
                "app_subpath": True,
                "strip_prefix": False,
            },
        },
        headers=admin,
    )
    assert enabled.status_code == 200
    body = enabled.json()
    assert body["version"] == 2
    assert body["route"]["app_subpath"] is True
    assert body["route"]["strip_prefix"] is True

    disabled = client.patch(
        f"/api/services/{service_id}",
        json={
            "version": 2,
            "route": {
                "prefix": "/subpath-update",
                "kind": "http",
                "upstream": "http://backend:8080",
                "roles": ["svc-subpath-update-read"],
                "app_subpath": False,
                "strip_prefix": False,
            },
        },
        headers=admin,
    )
    assert disabled.status_code == 200
    body = disabled.json()
    assert body["version"] == 3
    assert body["route"]["app_subpath"] is False
    assert body["route"]["strip_prefix"] is False


def test_create_service_rejects_app_subpath_on_s3_route(client, auth_headers):
    response = client.post(
        "/api/services",
        json=payload(
            "subpath-s3",
            route={
                "prefix": "/subpath-s3",
                "kind": "s3",
                "app_subpath": True,
                "s3": {"endpoint": "http://minio:9000", "bucket": "assets"},
                "roles": ["assets-reader"],
            },
        ),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == "route.app_subpath"


def test_renderer_reads_route_fields(client, auth_headers):
    from app.services.routes import render_document
    from app.models.db import Service
    from sqlmodel import select

    admin = auth_headers(("vindegis-admin",))
    created = client.post("/api/services", json=payload("render-demo"), headers=admin).json()

    with Session(get_engine()) as session:
        service = session.get(Service, created["id"])
        document = render_document([service])
    route = next(item for item in document if item["name"] == "render-demo")
    assert route["prefix"] == "/render-demo"
    assert route["upstream"] == "http://backend:8080"
    assert route["roles"] == ["svc-render-demo-read"]
    assert "kind" not in route
    assert json.dumps(document).find("super-secret") == -1
