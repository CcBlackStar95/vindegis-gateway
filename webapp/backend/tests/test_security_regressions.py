import json
import uuid
from pathlib import Path

from sqlmodel import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.models.db import Service
from app.services import catalog
from app.services.deployer import CommandResult, Deployer

ADMIN = "vindegis-admin"
VIEWER = "vindegis-viewer"

SECRET_VALUE = "super-secret-env-8f2c"
PLAIN_VALUE = "plain-visible-8f2c"
WEBAPP_SECRET = "webapp-secret-key-8f2c"
ADMIN_CLIENT_SECRET = "panel-admin-client-secret-8f2c"


def _slug(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _payload(slug: str) -> dict:
    return {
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


def _create_service(client, auth_headers, slug: str) -> dict:
    response = client.post(
        "/api/services",
        json=_payload(slug),
        headers=auth_headers((ADMIN,)),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_env(client, auth_headers, service_id: int) -> dict:
    response = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": SECRET_VALUE, "is_secret": True},
                {"key": "MODE", "value": PLAIN_VALUE, "is_secret": False},
            ]
        },
        headers=auth_headers((ADMIN,)),
    )
    assert response.status_code == 200, response.text
    return response.json()


def _assert_absent(payload, *values: str) -> None:
    text = json.dumps(payload)
    for value in values:
        assert value not in text


def test_service_secret_is_masked_and_absent_from_read_models(client, auth_headers):
    service = _create_service(client, auth_headers, _slug("sec-rm"))
    env_detail = _set_env(client, auth_headers, service["id"])

    _assert_absent(env_detail, SECRET_VALUE)
    env = {item["key"]: item for item in env_detail["env"]}
    assert env["API_TOKEN"]["value"] is None
    assert env["API_TOKEN"]["value_set"] is True
    assert env["API_TOKEN"]["is_secret"] is True
    assert env["MODE"]["value"] == PLAIN_VALUE
    assert env["MODE"]["value_set"] is True

    detail = client.get(
        f"/api/services/{service['id']}", headers=auth_headers((VIEWER,))
    )
    assert detail.status_code == 200
    detail_body = detail.json()
    _assert_absent(detail_body, SECRET_VALUE)
    detail_env = {item["key"]: item for item in detail_body["env"]}
    assert detail_env["API_TOKEN"]["value"] is None
    assert detail_env["API_TOKEN"]["value_set"] is True
    assert detail_env["MODE"]["value"] == PLAIN_VALUE

    listed = client.get("/api/services", headers=auth_headers((VIEWER,)))
    assert listed.status_code == 200
    _assert_absent(listed.json(), SECRET_VALUE)
    listed_item = next(item for item in listed.json() if item["id"] == service["id"])
    assert "env" not in listed_item

    audit = client.get(
        f"/api/audit?service={service['id']}&limit=500",
        headers=auth_headers((ADMIN,)),
    )
    assert audit.status_code == 200
    assert audit.json()["total"] >= 2
    _assert_absent(audit.json(), SECRET_VALUE)

    health = client.get("/api/health")
    assert health.status_code == 200
    _assert_absent(health.json(), SECRET_VALUE)

    settings = client.get("/api/settings", headers=auth_headers((ADMIN,)))
    assert settings.status_code == 200
    _assert_absent(settings.json(), SECRET_VALUE)


def test_service_secret_is_absent_from_error_responses(client, auth_headers):
    service = _create_service(client, auth_headers, _slug("sec-err"))
    _set_env(client, auth_headers, service["id"])
    admin = auth_headers((ADMIN,))

    responses = [
        client.get("/api/services/999999999", headers=admin),
        client.patch(
            f"/api/services/{service['id']}",
            json={"version": 999, "name": "stale"},
            headers=admin,
        ),
        client.put(
            f"/api/services/{service['id']}/env",
            json={"vars": [{"key": "BAD KEY", "value": SECRET_VALUE, "is_secret": False}]},
            headers=admin,
        ),
        client.get("/api/settings", headers=auth_headers((VIEWER,))),
        client.get("/api/services"),
        client.post(
            "/api/services",
            json=_payload(_slug("sec-bad")),
            headers=auth_headers((VIEWER,)),
        ),
    ]
    expected = [404, 409, 422, 403, 401, 403]
    for response, status in zip(responses, expected):
        assert response.status_code == status, response.text
        assert SECRET_VALUE not in response.text
        assert PLAIN_VALUE not in response.text


def test_logs_scrub_service_secret(client, auth_headers, tmp_path):
    service = _create_service(client, auth_headers, _slug("sec-log"))
    _set_env(client, auth_headers, service["id"])

    class FakeRunner:
        def __init__(self, result: CommandResult):
            self.result = result

        def run(self, args, cwd, timeout=None):
            return self.result

    with Session(get_engine()) as session:
        row = session.get(Service, service["id"])
        envs = catalog.env_list(session, service["id"])
        assert row is not None
        settings = Settings(
            _env_file=None,
            service_root=str(tmp_path / "services"),
            service_network="test-services",
            docker_binary="docker",
            compose_timeout_seconds=2,
        )
        directory = Path(settings.service_root) / row.slug
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
        runner = FakeRunner(CommandResult(0, f"log {SECRET_VALUE} and {PLAIN_VALUE}\n"))
        output = Deployer(settings=settings, runner=runner).logs(row, envs, tail=10)

    assert SECRET_VALUE not in output
    assert PLAIN_VALUE not in output
    assert "***" in output


def test_panel_configuration_secrets_never_appear_in_api_responses(
    client, auth_headers, monkeypatch
):
    monkeypatch.setenv("WEBAPP_SECRET_KEY", WEBAPP_SECRET)
    monkeypatch.setenv("WEBAPP_KEYCLOAK_ADMIN_CLIENT_SECRET", ADMIN_CLIENT_SECRET)
    get_settings.cache_clear()
    admin = auth_headers((ADMIN,))

    responses = [
        client.get("/api/settings", headers=admin),
        client.get("/api/health"),
        client.get("/api/me", headers=admin),
        client.get("/api/services", headers=admin),
        client.get("/api/audit", headers=admin),
        client.get("/api/settings", headers=auth_headers((VIEWER,))),
        client.get("/api/services/999999999", headers=admin),
    ]
    for response in responses:
        assert response.status_code in {200, 403, 404}, response.text
        assert WEBAPP_SECRET not in response.text
        assert ADMIN_CLIENT_SECRET not in response.text
        assert "WEBAPP_SECRET_KEY" not in response.text
        assert "keycloak_admin_client_secret" not in response.text

    settings = responses[0].json()
    assert settings["secret_key_configured"] is True
    assert settings["keycloak_admin_configured"] is True
