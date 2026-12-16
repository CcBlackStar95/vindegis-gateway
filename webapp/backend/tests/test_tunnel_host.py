import json

import pytest
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_engine
from app.models.db import Service


def payload(slug: str, **overrides) -> dict:
    body = {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "",
        "enabled": True,
        "endpoints": [
            {
                "name": "default",
                "internal_port": 5455,
                "prefix": f"/{slug}",
                "kind": "tcp",
                "tunnel_enabled": True,
                "tunnel_host": "host.docker.internal",
            }
        ],
    }
    body.update(overrides)
    return body


def use_map(monkeypatch, tmp_path):
    path = tmp_path / "tunnel" / "services.json"
    monkeypatch.setenv("WEBAPP_TUNNEL_MAP_PATH", str(path))
    get_settings.cache_clear()
    return path


def allow_host_targets(monkeypatch):
    monkeypatch.setenv("WEBAPP_TUNNEL_ALLOW_HOST_TARGETS", "1")
    get_settings.cache_clear()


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
    with Session(get_engine()) as session:
        from app.services import tunnel as tunnel_service

        tunnel_service.sync(session)


def test_host_target_is_rejected_when_disabled(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)

    response = client.post(
        "/api/services",
        json=payload("host-off"),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "validation_error"
    assert detail["field"] == "endpoints.0.tunnel_host"


def test_host_target_requires_an_unmanaged_service(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)

    response = client.post(
        "/api/services",
        json=payload("host-managed", image="nginx:1.27"),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["field"] == "endpoints.0.tunnel_host"
    assert "unmanaged" in response.json()["detail"]["message"]


def test_host_target_rejects_localhost_and_ips(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)

    for slug, host in (
        ("host-local", "localhost"),
        ("host-loopback", "127.0.0.1"),
        ("host-metadata", "metadata.google.internal"),
    ):
        body = payload(slug)
        body["endpoints"][0]["tunnel_host"] = host
        response = client.post(
            "/api/services", json=body, headers=auth_headers(("vindegis-admin",))
        )
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["field"] == "endpoints.0.tunnel_host"


def test_host_target_is_written_to_the_tunnel_map(
    client, auth_headers, monkeypatch, tmp_path
):
    path = use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)

    response = client.post(
        "/api/services",
        json=payload("host-map"),
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 201, response.text
    assert response.json()["endpoints"][0]["tunnel_host"] == "host.docker.internal"
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["services"]["host-map"] == {
        "host": "host.docker.internal",
        "port": 5455,
    }

    detail = client.get(
        f"/api/services/{response.json()['id']}",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert detail.status_code == 200
    assert detail.json()["endpoints"][0]["tunnel_host"] == "host.docker.internal"

def test_empty_tunnel_flag_env_is_false(monkeypatch):
    monkeypatch.setenv("WEBAPP_TUNNEL_ALLOW_HOST_TARGETS", "")
    get_settings.cache_clear()
    assert get_settings().tunnel_allow_host_targets is False


def test_image_change_clears_a_stale_host_target(
    client, auth_headers, monkeypatch, tmp_path
):
    path = use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)
    created = client.post(
        "/api/services",
        json=payload("host-stale"),
        headers=auth_headers(("vindegis-admin",)),
    ).json()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["services"]["host-stale"]["host"] == "host.docker.internal"

    response = client.patch(
        f"/api/services/{created['id']}",
        json={"version": 1, "image": "nginx:1.27"},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 200, response.text
    assert response.json()["endpoints"][0]["tunnel_host"] is None
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["services"]["host-stale"]["host"] == "host-stale"


def test_retired_tunnel_name_cannot_be_reused_by_another_service(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)
    created = client.post(
        "/api/services",
        json=payload("retire-a"),
        headers=auth_headers(("vindegis-admin",)),
    ).json()
    disabled = client.patch(
        f"/api/services/{created['id']}",
        json={"version": 1, "tunnel_enabled": False},
        headers=auth_headers(("vindegis-admin",)),
    )
    assert disabled.status_code == 200, disabled.text

    body = payload("retire-b")
    body["endpoints"][0]["tunnel_host"] = None
    body["endpoints"][0]["tunnel_name"] = "retire-a"
    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "tunnel_name_retired"

    reenabled = client.patch(
        f"/api/services/{created['id']}",
        json={"version": disabled.json()["version"], "tunnel_enabled": True},
        headers=auth_headers(("vindegis-admin",)),
    )
    assert reenabled.status_code == 200, reenabled.text
    assert reenabled.json()["endpoints"][0]["tunnel_name"] == "retire-a"


def test_numeric_tunnel_slug_is_rejected(client, auth_headers, monkeypatch, tmp_path):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)
    body = payload("1684301000")
    body["endpoints"][0]["tunnel_host"] = None
    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["field"] == "endpoints.0.tunnel_name"


def test_custom_tunnel_name_cannot_alias_another_service(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)
    first = payload("name-a")
    first["endpoints"][0]["tunnel_host"] = None
    assert client.post(
        "/api/services", json=first, headers=auth_headers(("vindegis-admin",))
    ).status_code == 201

    second = payload("name-b")
    second["endpoints"][0]["tunnel_host"] = None
    second["endpoints"][0]["tunnel_name"] = "name-a"
    response = client.post(
        "/api/services", json=second, headers=auth_headers(("vindegis-admin",))
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "tunnel_name_taken"


def test_legacy_numeric_tunnel_slug_is_rejected(
    client, auth_headers, monkeypatch, tmp_path
):
    use_map(monkeypatch, tmp_path)
    allow_host_targets(monkeypatch)
    body = {
        "slug": "1684301001",
        "name": "Legacy numeric",
        "image": "",
        "internal_port": 5455,
        "tunnel_enabled": True,
        "route": {"prefix": "/1684301001", "kind": "tcp"},
    }
    response = client.post(
        "/api/services", json=body, headers=auth_headers(("vindegis-admin",))
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["field"] == "slug"
