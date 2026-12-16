"""Security guard regressions for panel-wide authorization policy.

Panel roles are global by design: a viewer may read every service and the
audit log, an operator may read logs/status and run lifecycle actions on every
service, and only an admin mutates configuration. Per-service ``svc-*`` roles
are gateway authorization data and do not scope the panel.
"""

import json

from test_authz_matrix import (  # noqa: F401 - fixture is imported for discovery
    ADMIN,
    OPERATOR,
    VIEWER,
    create_service,
    external_fakes,
    unique_slug,
)


def _set_env(client, auth_headers, service_id: int, secret: str, plain: str) -> None:
    response = client.put(
        f"/api/services/{service_id}/env",
        json={
            "vars": [
                {"key": "API_TOKEN", "value": secret, "is_secret": True},
                {"key": "MODE", "value": plain, "is_secret": False},
            ]
        },
        headers=auth_headers((ADMIN,)),
    )
    assert response.status_code == 200, response.text


def test_foreign_origin_gets_no_cors_allow_header(client, auth_headers):
    headers = {"Origin": "https://evil.test", **auth_headers((VIEWER,))}

    health = client.get("/api/health", headers=headers)
    assert health.status_code == 200
    assert "access-control-allow-origin" not in health.headers

    services = client.get("/api/services", headers=headers)
    assert services.status_code == 200
    assert "access-control-allow-origin" not in services.headers


def test_cookie_only_auth_is_rejected(client, token_factory):
    token = token_factory(("vindegis-admin",))
    response = client.get("/api/me", headers={"Cookie": f"access_token={token}"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "missing_token"


def test_svc_only_token_can_read_identity_but_not_the_panel(client, auth_headers):
    headers = auth_headers(("svc-unrelated-read",))

    me = client.get("/api/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["roles"] == ["svc-unrelated-read"]

    services = client.get("/api/services", headers=headers)
    assert services.status_code == 403
    assert services.json()["detail"]["code"] == "forbidden"
    assert services.json()["detail"]["required_roles"] == [VIEWER]


def test_viewer_reads_two_services_with_secrets_masked(
    client, auth_headers, external_fakes
):
    first = create_service(client, auth_headers, unique_slug("guard-a"))
    second = create_service(client, auth_headers, unique_slug("guard-b"))
    first_secret = f"first-secret-{first['slug']}"
    second_secret = f"second-secret-{second['slug']}"
    _set_env(client, auth_headers, first["id"], first_secret, "plain-first")
    _set_env(client, auth_headers, second["id"], second_secret, "plain-second")
    viewer = auth_headers((VIEWER,))

    for service, secret, plain in (
        (first, first_secret, "plain-first"),
        (second, second_secret, "plain-second"),
    ):
        response = client.get(f"/api/services/{service['id']}", headers=viewer)
        assert response.status_code == 200
        assert secret not in response.text
        env = {item["key"]: item for item in response.json()["env"]}
        assert env["API_TOKEN"]["value"] is None
        assert env["API_TOKEN"]["value_set"] is True
        assert env["MODE"]["value"] == plain

    assert first_secret not in json.dumps(client.get("/api/services", headers=viewer).json())


def test_operator_reads_and_mutates_lifecycle_across_two_services(
    client, auth_headers, external_fakes
):
    first = create_service(client, auth_headers, unique_slug("guard-op"))
    second = create_service(client, auth_headers, unique_slug("guard-op"))
    operator = auth_headers((OPERATOR,))
    slugs = {first["slug"], second["slug"]}

    for service in (first, second):
        status = client.get(f"/api/services/{service['id']}/status", headers=operator)
        assert status.status_code == 200
        logs = client.get(
            f"/api/services/{service['id']}/logs?tail=25", headers=operator
        )
        assert logs.status_code == 200
        for action in ("start", "stop", "restart", "deploy"):
            response = client.post(
                f"/api/services/{service['id']}/{action}", headers=operator
            )
            assert response.status_code == 200, f"{action}: {response.text}"

    touched = {call[1] for call in external_fakes.deployer.calls if len(call) > 1}
    assert slugs <= touched


def test_viewer_reads_audit_across_services_and_filters_are_not_authorization(
    client, auth_headers, external_fakes
):
    first = create_service(client, auth_headers, unique_slug("guard-audit"))
    second = create_service(client, auth_headers, unique_slug("guard-audit"))
    viewer = auth_headers((VIEWER,))

    for service in (first, second):
        response = client.get(
            f"/api/audit?service={service['id']}", headers=viewer
        )
        assert response.status_code == 200
        page = response.json()
        assert page["total"] >= 1
        assert any(
            item["target_id"] == str(service["id"]) for item in page["items"]
        )

    unrelated = client.get(
        "/api/audit?service=999999999&actor=someone-else&action=service.create",
        headers=viewer,
    )
    assert unrelated.status_code == 200
    assert unrelated.json()["items"] == []
