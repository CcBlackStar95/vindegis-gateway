import json

import pytest
from sqlmodel import Session, select

from app.db import get_engine
from app.models.db import Audit
from app.services import audit as audit_service


@pytest.mark.parametrize(
    ("roles", "audit_status", "settings_status"),
    [
        (("vindegis-viewer",), 200, 403),
        (("vindegis-operator",), 200, 403),
        (("vindegis-admin",), 200, 200),
        ((), 403, 403),
    ],
)
def test_panel_role_matrix(client, auth_headers, roles, audit_status, settings_status):
    headers = auth_headers(roles)

    assert client.get("/api/audit", headers=headers).status_code == audit_status
    assert client.get("/api/settings", headers=headers).status_code == settings_status


def test_admin_alone_satisfies_viewer(client, auth_headers):
    response = client.get("/api/audit", headers=auth_headers(("vindegis-admin",)))

    assert response.status_code == 200


def test_operator_alone_satisfies_viewer(client, auth_headers):
    response = client.get("/api/audit", headers=auth_headers(("vindegis-operator",)))

    assert response.status_code == 200


def test_denied_request_is_audited(client, auth_headers):
    headers = auth_headers(("vindegis-viewer",), sub="denied-viewer", email="denied@example.test")

    denied = client.get("/api/settings", headers=headers)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "forbidden"

    listed = client.get(
        "/api/audit?actor=denied-viewer",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["action"] == "authz.denied"
    assert items[0]["result"] == "error"
    assert items[0]["target_id"] == "GET /api/settings"
    assert items[0]["summary"]["required_roles"] == ["vindegis-admin"]


def test_admin_reads_settings_without_secrets(client, auth_headers):
    response = client.get("/api/settings", headers=auth_headers(("vindegis-admin",)))

    assert response.status_code == 200
    body = response.json()
    assert body["gateway_container"] == "vindegis-gateway"
    assert body["panel_roles"]["admin"] == "vindegis-admin"
    assert body["keycloak_issuer"] == "https://keycloak.test/realms/vindegis"
    assert body["secret_key_configured"] is True
    payload = json.dumps(body)
    assert "test-secret-key" not in payload
    assert "keycloak_admin_client_secret" not in payload


def test_audit_scrubs_secret_keys(client):
    with Session(get_engine()) as session:
        entry = audit_service.record(
            session,
            actor_sub="scrub-user",
            action="service.update",
            target_type="service",
            target_id="demo",
            summary={
                "name": "visible",
                "password": "hunter2",
                "nested": {"client_secret": "shh", "access_token": "tok", "port": 8080},
                "items": [{"api_key": "abc"}],
            },
        )
        payload = audit_service.to_out(entry).summary

    assert payload["name"] == "visible"
    assert payload["password"] == "***"
    assert payload["nested"]["client_secret"] == "***"
    assert payload["nested"]["access_token"] == "***"
    assert payload["nested"]["port"] == 8080
    assert payload["items"][0]["api_key"] == "***"
    assert "hunter2" not in json.dumps(payload)
    assert "shh" not in json.dumps(payload)


def test_audit_filters_and_pagination(client):
    with Session(get_engine()) as session:
        for index in range(3):
            audit_service.record(
                session,
                actor_sub="filter-user",
                action="service.update",
                target_type="service",
                target_id=f"svc-{index}",
                result="ok" if index < 2 else "error",
                summary={"index": index},
            )
        rows, total = audit_service.list_entries(session, actor="filter-user", result="ok")
        service_rows, service_total = audit_service.list_entries(
            session, service="svc-1", actor="filter-user"
        )
        paged, _ = audit_service.list_entries(session, actor="filter-user", limit=1, offset=2)

    assert total == 2
    assert [row.target_id for row in rows] == ["svc-1", "svc-0"]
    assert service_total == 1
    assert service_rows[0].target_id == "svc-1"
    assert len(paged) == 1


def test_audit_api_rejects_unknown_result(client, auth_headers):
    response = client.get("/api/audit?result=maybe", headers=auth_headers(("vindegis-admin",)))

    assert response.status_code == 422


def test_denied_audit_rows_are_persisted_in_the_table(client, auth_headers):
    headers = auth_headers(("vindegis-viewer",), sub="table-check-user")
    assert client.get("/api/settings", headers=headers).status_code == 403

    with Session(get_engine()) as session:
        rows = session.exec(
            select(Audit).where(Audit.actor_sub == "table-check-user")
        ).all()

    assert len(rows) == 1
    assert rows[0].action == "authz.denied"
