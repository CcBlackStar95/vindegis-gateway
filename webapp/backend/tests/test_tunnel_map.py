import json

from app.config import get_settings


def payload(slug, **overrides):
    body = {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "internal_port": 8080,
        "restart_policy": "unless-stopped",
        "enabled": True,
        "tunnel_enabled": False,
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


def use_map(monkeypatch, tmp_path):
    path = tmp_path / "tunnel" / "services.json"
    monkeypatch.setenv("WEBAPP_TUNNEL_MAP_PATH", str(path))
    get_settings.cache_clear()
    return path


def read_map(path):
    assert path.exists()
    return json.loads(path.read_text(encoding="utf-8"))


def test_tunnel_map_tracks_create_update_and_disabled_services(client, auth_headers, monkeypatch, tmp_path):
    path = use_map(monkeypatch, tmp_path)
    admin = auth_headers(("vindegis-admin",))

    created = client.post(
        "/api/services",
        json=payload("tun-demo", internal_port=9101, tunnel_enabled=True),
        headers=admin,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["tunnel_enabled"] is True
    assert read_map(path) == {
        "version": 1,
        "services": {"tun-demo": {"host": "tun-demo", "port": 9101}},
    }

    plain = client.post(
        "/api/services",
        json=payload("tun-plain", internal_port=9202),
        headers=admin,
    )
    assert plain.status_code == 201
    assert plain.json()["tunnel_enabled"] is False

    disabled = client.post(
        "/api/services",
        json=payload("tun-disabled", internal_port=9303, enabled=False, tunnel_enabled=True),
        headers=admin,
    )
    assert disabled.status_code == 201
    assert read_map(path)["services"] == {"tun-demo": {"host": "tun-demo", "port": 9101}}

    enabled_plain = client.patch(
        f"/api/services/{plain.json()['id']}",
        json={"version": 1, "tunnel_enabled": True, "internal_port": 9203},
        headers=admin,
    )
    assert enabled_plain.status_code == 200
    assert enabled_plain.json()["tunnel_enabled"] is True
    assert read_map(path)["services"] == {
        "tun-demo": {"host": "tun-demo", "port": 9101},
        "tun-plain": {"host": "tun-plain", "port": 9203},
    }

    opted_out = client.patch(
        f"/api/services/{body['id']}",
        json={"version": 1, "tunnel_enabled": False},
        headers=admin,
    )
    assert opted_out.status_code == 200
    assert opted_out.json()["tunnel_enabled"] is False
    assert read_map(path)["services"] == {
        "tun-plain": {"host": "tun-plain", "port": 9203},
    }

    hidden = client.patch(
        f"/api/services/{plain.json()['id']}",
        json={"version": 2, "enabled": False},
        headers=admin,
    )
    assert hidden.status_code == 200
    assert read_map(path)["services"] == {}

    listed = client.get("/api/services", headers=admin)
    assert listed.status_code == 200
    by_slug = {item["slug"]: item for item in listed.json()}
    assert by_slug["tun-demo"]["tunnel_enabled"] is False
    assert by_slug["tun-plain"]["tunnel_enabled"] is True
    assert by_slug["tun-disabled"]["enabled"] is False


def test_delete_tunnel_enabled_service_removes_map_entry(
    client, auth_headers, monkeypatch, tmp_path
):
    from app.main import app
    from app.services.deployer import get_deployer
    from app.services.gateway import get_gateway_manager

    class StubDeployer:
        def paths(self, service):
            directory = tmp_path / service.slug
            return directory / "compose.yaml", directory / ".env"

        def stop(self, service):
            return None

    class StubManager:
        def apply(self, document):
            self.document = document

    path = use_map(monkeypatch, tmp_path)
    deployer = StubDeployer()
    manager = StubManager()
    app.dependency_overrides[get_deployer] = lambda: deployer
    app.dependency_overrides[get_gateway_manager] = lambda: manager
    try:
        admin = auth_headers(("vindegis-admin",))
        created = client.post(
            "/api/services",
            json=payload("tun-delete", internal_port=9404, tunnel_enabled=True),
            headers=admin,
        )
        assert created.status_code == 201
        assert read_map(path)["services"] == {
            "tun-delete": {"host": "tun-delete", "port": 9404},
        }

        deleted = client.delete(f"/api/services/{created.json()['id']}", headers=admin)
        assert deleted.status_code == 204
        assert read_map(path)["services"] == {}
    finally:
        app.dependency_overrides.pop(get_deployer, None)
        app.dependency_overrides.pop(get_gateway_manager, None)
