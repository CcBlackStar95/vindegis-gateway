from urllib.parse import urljoin

from keycloak.exceptions import KeycloakGetError
import pytest

from app.config import Settings
from app.main import app
from app.services.keycloak import (
    KeycloakService,
    _build_client,
    get_keycloak_admin,
)


def test_admin_client_preserves_a_proxy_path_prefix():
    settings = Settings(
        _env_file=None,
        keycloak_url="https://sso.example.com/auth",
        keycloak_realm="vindegis",
        keycloak_admin_client_id="vindegis-admin-service",
        keycloak_admin_client_secret="secret",
    )

    client = _build_client(settings)

    assert client.connection.base_url == "https://sso.example.com/auth/"
    assert (
        urljoin(client.connection.base_url, "admin/realms/vindegis/users")
        == "https://sso.example.com/auth/admin/realms/vindegis/users"
    )


class FakeKeycloakAdmin:
    def __init__(self):
        self.users = {
            "user-viewer": {
                "id": "user-viewer",
                "username": "viewer",
                "email": "viewer@example.test",
                "firstName": "Vera",
                "lastName": "Viewer",
                "enabled": True,
            },
            "user-admin": {
                "id": "user-admin",
                "username": "admin",
                "email": "admin@example.test",
                "firstName": "Ada",
                "lastName": "Admin",
                "enabled": True,
            },
        }
        self.realm_roles = {
            name: {"id": f"role-{name}", "name": name}
            for name in ("vindegis-admin", "vindegis-operator", "vindegis-viewer")
        }
        self.user_roles = {
            "user-viewer": {"vindegis-viewer"},
            "user-admin": {"vindegis-admin"},
        }
        self.created = []
        self.assigned = []
        self.deleted = []
        self.fail_on = None

    def _maybe_fail(self, name):
        if self.fail_on == name:
            raise RuntimeError("upstream failure")

    def get_users(self, query=None):
        self._maybe_fail("get_users")
        users = list(self.users.values())
        needle = (query or {}).get("search", "").lower()
        if needle:
            users = [user for user in users if needle in user["username"].lower()]
        return users

    def get_user(self, user_id):
        self._maybe_fail("get_user")
        if user_id not in self.users:
            raise KeycloakGetError("not found", response_code=404, response_body=b"{}")
        return self.users[user_id]

    def get_realm_roles(self):
        self._maybe_fail("get_realm_roles")
        return list(self.realm_roles.values())

    def create_realm_role(self, payload, skip_exists=False):
        self._maybe_fail("create_realm_role")
        name = payload["name"]
        role = self.realm_roles.get(name)
        if role is not None:
            return role["id"] if not skip_exists else None
        role = {"id": f"role-{name}", "name": name}
        self.realm_roles[name] = role
        self.created.append(name)
        return role["id"]

    def _role_rep(self, name):
        if name not in self.realm_roles:
            self.realm_roles[name] = {"id": f"role-{name}", "name": name}
        return self.realm_roles[name]

    def get_realm_roles_of_user(self, user_id):
        self._maybe_fail("get_realm_roles_of_user")
        self.get_user(user_id)
        return [self._role_rep(name) for name in sorted(self.user_roles.get(user_id, set()))]

    def assign_realm_roles(self, user_id, roles):
        self._maybe_fail("assign_realm_roles")
        self.get_user(user_id)
        for role in roles:
            self.user_roles.setdefault(user_id, set()).add(role["name"])
            self.assigned.append(role["name"])

    def delete_realm_roles_of_user(self, user_id, roles):
        self._maybe_fail("delete_realm_roles_of_user")
        self.get_user(user_id)
        for role in roles:
            self.user_roles.setdefault(user_id, set()).discard(role["name"])
            self.deleted.append(role["name"])


def service_payload(slug):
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


def create_service(client, auth_headers, slug):
    response = client.post(
        "/api/services",
        json=service_payload(slug),
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def fake_admin():
    admin = FakeKeycloakAdmin()
    app.dependency_overrides[get_keycloak_admin] = lambda: KeycloakService(client=admin)
    try:
        yield admin
    finally:
        app.dependency_overrides.pop(get_keycloak_admin, None)


def test_admin_lists_users_and_viewer_is_forbidden(client, auth_headers, fake_admin):
    listed = client.get("/api/users?search=view", headers=auth_headers(("vindegis-admin",)))
    assert listed.status_code == 200
    assert [user["username"] for user in listed.json()] == ["viewer"]
    assert listed.json()[0]["first_name"] == "Vera"

    denied = client.get("/api/users", headers=auth_headers(("vindegis-viewer",)))
    assert denied.status_code == 403


def test_admin_gets_roles_with_available_services(client, auth_headers, fake_admin):
    service = create_service(client, auth_headers, "access-get")
    fake_admin.user_roles["user-viewer"].add("svc-access-get-read")

    response = client.get(
        "/api/users/user-viewer/roles",
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "user-viewer"
    assert body["service_roles"] == ["svc-access-get-read"]
    assert body["panel_roles"] == ["vindegis-viewer"]
    available = {item["slug"]: item for item in body["available_services"]}
    assert available["access-get"]["service_id"] == service["id"]
    assert available["access-get"]["read_role"] == "svc-access-get-read"
    assert available["access-get"]["write_role"] == "svc-access-get-write"
    assert available["access-get"]["tunnel_role"] == "svc-access-get-tunnel"


def test_per_service_tunnel_role_is_assignable(client, auth_headers, fake_admin):
    body = service_payload("access-tunnel")
    body["tunnel_enabled"] = True
    created = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert created.status_code == 201
    assert "svc-access-tunnel-tunnel" in created.json()["service_roles"]

    response = client.put(
        "/api/users/user-viewer/roles",
        json={"roles": ["svc-access-tunnel-tunnel"]},
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 200
    assert response.json()["service_roles"] == ["svc-access-tunnel-tunnel"]
    assert "svc-access-tunnel-tunnel" in fake_admin.user_roles["user-viewer"]


def test_unknown_service_role_is_rejected_and_audited(client, auth_headers, fake_admin):
    create_service(client, auth_headers, "access-invalid")
    headers = auth_headers(("vindegis-admin",), sub="unknown-role-user")

    response = client.put(
        "/api/users/user-viewer/roles",
        json={"roles": ["svc-missing-read"]},
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unknown_service_role"
    assert fake_admin.assigned == []
    assert fake_admin.deleted == []

    audit = client.get(
        "/api/audit?actor=unknown-role-user&action=user.roles&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert audit.json()["items"][0]["target_type"] == "user"
    assert audit.json()["items"][0]["target_id"] == "user-viewer"
    assert audit.json()["items"][0]["error"] == "unknown_service_role"


def test_put_replaces_service_roles_preserves_panel_and_audits(
    client, auth_headers, fake_admin
):
    create_service(client, auth_headers, "access-put")
    fake_admin.user_roles["user-viewer"].add("svc-legacy-read")
    headers = auth_headers(("vindegis-admin",), sub="roles-success-user")

    response = client.put(
        "/api/users/user-viewer/roles",
        json={
            "roles": [
                "svc-access-put-read",
                "svc-access-put-write",
                "svc-access-put-read",
            ]
        },
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["service_roles"] == ["svc-access-put-read", "svc-access-put-write"]
    assert body["panel_roles"] == ["vindegis-viewer"]
    assert fake_admin.user_roles["user-viewer"] == {
        "vindegis-viewer",
        "svc-access-put-read",
        "svc-access-put-write",
    }
    assert fake_admin.deleted == ["svc-legacy-read"]

    audit = client.get(
        "/api/audit?actor=roles-success-user&action=user.roles&result=ok",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.status_code == 200
    item = audit.json()["items"][0]
    assert item["summary"]["added"] == ["svc-access-put-read", "svc-access-put-write"]
    assert item["summary"]["removed"] == ["svc-legacy-read"]
    assert item["summary"]["roles"] == ["svc-access-put-read", "svc-access-put-write"]


def test_keycloak_failure_is_mapped_and_audited(client, auth_headers, fake_admin):
    create_service(client, auth_headers, "access-fail")
    fake_admin.fail_on = "assign_realm_roles"
    headers = auth_headers(("vindegis-admin",), sub="roles-failure-user")

    response = client.put(
        "/api/users/user-viewer/roles",
        json={"roles": ["svc-access-fail-read"]},
        headers=headers,
    )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "keycloak_unavailable"

    audit = client.get(
        "/api/audit?actor=roles-failure-user&action=user.roles&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert audit.json()["items"][0]["error"] == "keycloak_unavailable"


def test_unknown_user_is_404(client, auth_headers, fake_admin):
    response = client.get(
        "/api/users/missing-user/roles",
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "user_not_found"


def test_unconfigured_keycloak_is_503(client, auth_headers):
    response = client.get("/api/users", headers=auth_headers(("vindegis-admin",)))

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "keycloak_not_configured"


def test_tunnel_role_is_rejected_for_a_non_tunnel_endpoint(client, auth_headers, fake_admin):
    service = create_service(client, auth_headers, "access-no-tunnel")
    tunnel_role = "svc-access-no-tunnel-tunnel"

    roles = client.get(
        "/api/users/user-viewer/roles",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert roles.status_code == 200
    available = {item["slug"]: item for item in roles.json()["available_services"]}
    assert available["access-no-tunnel"]["tunnel_role"] == tunnel_role
    assert available["access-no-tunnel"]["tunnel_roles"] == []

    response = client.put(
        "/api/users/user-viewer/roles",
        json={"roles": [tunnel_role]},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "unknown_service_role"
    assert detail["roles"] == [tunnel_role]
    assert fake_admin.assigned == []
    assert fake_admin.deleted == []
    assert "svc-access-no-tunnel-tunnel" not in fake_admin.user_roles["user-viewer"]


def test_panel_role_cannot_be_assigned_through_the_service_role_endpoint(
    client, auth_headers, fake_admin
):
    create_service(client, auth_headers, "access-panel")

    response = client.put(
        "/api/users/user-admin/roles",
        json={"roles": ["vindegis-admin"]},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unknown_service_role"
    assert fake_admin.user_roles["user-admin"] == {"vindegis-admin"}
    assert fake_admin.assigned == []
    assert fake_admin.deleted == []


def test_empty_service_role_update_preserves_the_last_admin(client, auth_headers, fake_admin):
    create_service(client, auth_headers, "access-last-admin")

    response = client.put(
        "/api/users/user-admin/roles",
        json={"roles": []},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["service_roles"] == []
    assert body["panel_roles"] == ["vindegis-admin"]
    assert fake_admin.user_roles["user-admin"] == {"vindegis-admin"}
    assert fake_admin.assigned == []
    assert fake_admin.deleted == []


class FakeKeycloakAdminExtended(FakeKeycloakAdmin):
    def __init__(self):
        super().__init__()
        self.groups = {
            "group-service": {
                "id": "group-service",
                "name": "svc-demo",
                "path": "/svc-demo",
            }
        }
        self.group_roles = {"group-service": {"vindegis-viewer"}}
        self.group_members = {"group-service": {"user-viewer"}}
        self.components = [
            {"id": "ldap-1", "name": "corp-ldap", "providerId": "ldap"}
        ]
        self.sent_actions = []
        self.synced = []
        self.created_users = []
        self.connection = self

    def raw_put(self, path, data=None, **kwargs):
        self.sent_actions.append({"path": path, "data": data, "kwargs": kwargs})
        return {}

    def create_user(self, payload):
        user_id = f"user-created-{len(self.created_users) + 1}"
        self.users[user_id] = {
            "id": user_id,
            "username": payload["username"],
            "email": payload.get("email"),
            "firstName": payload.get("firstName"),
            "lastName": payload.get("lastName"),
            "enabled": payload.get("enabled", True),
        }
        self.user_roles[user_id] = set()
        self.created_users.append(user_id)
        return user_id

    def set_user_password(self, user_id, password, temporary=True):
        self.get_user(user_id)
        self.sent_actions.append(
            {"path": f"password/{user_id}", "temporary": temporary}
        )
        return {}

    def update_user(self, user_id, payload):
        user = self.get_user(user_id)
        user.update(payload)
        return user

    def delete_user(self, user_id):
        self.get_user(user_id)
        self.users.pop(user_id, None)
        self.user_roles.pop(user_id, None)
        return {}

    def get_realm_role_members(self, role_name, query=None):
        return [
            user
            for user_id, user in self.users.items()
            if role_name in self.user_roles.get(user_id, set())
        ]

    def get_components(self, query=None):
        return list(self.components)

    def sync_users(self, storage_id, action):
        self.synced.append({"storage_id": storage_id, "action": action})
        return {}

    def get_groups(self, query=None):
        groups = list(self.groups.values())
        needle = (query or {}).get("search", "").lower()
        if needle:
            groups = [g for g in groups if needle in g["name"].lower()]
        return groups

    def get_group(self, group_id):
        if group_id not in self.groups:
            raise KeycloakGetError("not found", response_code=404, response_body=b"{}")
        return self.groups[group_id]

    def create_group(self, payload, parent=None, skip_exists=False):
        group_id = f"group-created-{len(self.groups) + 1}"
        self.groups[group_id] = {
            "id": group_id,
            "name": payload["name"],
            "path": f"/{payload['name']}",
        }
        self.group_roles[group_id] = set()
        self.group_members[group_id] = set()
        return group_id

    def delete_group(self, group_id):
        self.get_group(group_id)
        self.groups.pop(group_id, None)
        self.group_roles.pop(group_id, None)
        self.group_members.pop(group_id, None)
        return {}

    def get_group_realm_roles(self, group_id, brief_representation=True):
        self.get_group(group_id)
        return [self._role_rep(name) for name in self.group_roles.get(group_id, set())]

    def assign_group_realm_roles(self, group_id, roles):
        self.get_group(group_id)
        for role in roles:
            self.group_roles.setdefault(group_id, set()).add(role["name"])

    def delete_group_realm_roles(self, group_id, roles):
        self.get_group(group_id)
        for role in roles:
            self.group_roles.setdefault(group_id, set()).discard(role["name"])

    def get_group_members(self, group_id, query=None):
        self.get_group(group_id)
        return [
            self.users[user_id]
            for user_id in self.group_members.get(group_id, set())
            if user_id in self.users
        ]

    def group_user_add(self, user_id, group_id):
        self.get_group(group_id)
        self.get_user(user_id)
        self.group_members.setdefault(group_id, set()).add(user_id)

    def group_user_remove(self, user_id, group_id):
        self.get_group(group_id)
        self.group_members.setdefault(group_id, set()).discard(user_id)


@pytest.fixture
def fake_admin_extended():
    admin = FakeKeycloakAdminExtended()
    app.dependency_overrides[get_keycloak_admin] = lambda: KeycloakService(client=admin)
    try:
        yield admin
    finally:
        app.dependency_overrides.pop(get_keycloak_admin, None)


def test_admin_creates_user_with_roles_and_audits_without_password(
    client, auth_headers, fake_admin_extended
):
    create_service(client, auth_headers, "group-create-user")
    headers = auth_headers(("vindegis-admin",), sub="create-user-admin")

    response = client.post(
        "/api/users",
        json={
            "username": "new.person",
            "email": "new@example.test",
            "first_name": "New",
            "last_name": "Person",
            "roles": ["svc-group-create-user-read"],
            "temporary_password": "topsecret",
        },
        headers=headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["username"] == "new.person"
    assert body["enabled"] is True
    assert body["id"] in fake_admin_extended.users
    assert "svc-group-create-user-read" in fake_admin_extended.user_roles[body["id"]]

    audit = client.get(
        "/api/audit?actor=create-user-admin&action=user.create",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert "topsecret" not in str(audit.json()["items"][0]["summary"])


def test_create_user_rejects_unknown_role_without_side_effects(
    client, auth_headers, fake_admin_extended
):
    create_service(client, auth_headers, "group-invalid-user")

    response = client.post(
        "/api/users",
        json={"username": "bad.role", "roles": ["svc-missing-read"]},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unknown_service_role"
    assert fake_admin_extended.created_users == []


def test_disable_last_admin_is_rejected(client, auth_headers, fake_admin_extended):
    response = client.patch(
        "/api/users/user-admin",
        json={"enabled": False},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "last_admin"
    assert fake_admin_extended.users["user-admin"]["enabled"] is True

    fake_admin_extended.users["user-admin-2"] = {
        "id": "user-admin-2",
        "username": "admin2",
        "email": "admin2@example.test",
        "firstName": "Ada",
        "lastName": "Two",
        "enabled": True,
    }
    fake_admin_extended.user_roles["user-admin-2"] = {"vindegis-admin"}
    allowed = client.patch(
        "/api/users/user-admin",
        json={"enabled": False},
        headers=auth_headers(("vindegis-admin",)),
    )
    assert allowed.status_code == 200
    assert allowed.json()["enabled"] is False


def test_send_actions_email_and_sync_users(client, auth_headers, fake_admin_extended):
    sent = client.post(
        "/api/users/user-viewer/send-actions-email",
        json={"actions": ["UPDATE_PASSWORD"]},
        headers=auth_headers(("vindegis-admin",)),
    )
    assert sent.status_code == 200
    assert fake_admin_extended.sent_actions[-1]["data"] == ["UPDATE_PASSWORD"]

    synced = client.post(
        "/api/users/sync",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert synced.status_code == 200
    assert synced.json()["synced"] == [
        {"id": "ldap-1", "name": "corp-ldap", "provider": "ldap", "ok": True}
    ]
    assert fake_admin_extended.synced == [
        {"storage_id": "ldap-1", "action": "triggerFullSync"}
    ]


def test_group_lifecycle_roles_and_members(client, auth_headers, fake_admin_extended):
    create_service(client, auth_headers, "group-demo")
    headers = auth_headers(("vindegis-admin",))

    created = client.post(
        "/api/groups",
        json={"name": "svc-group-demo", "roles": ["svc-group-demo-read"]},
        headers=headers,
    )
    assert created.status_code == 201
    group = created.json()
    assert group["name"] == "svc-group-demo"
    assert group["service_roles"] == ["svc-group-demo-read"]
    assert "group-demo" in {
        item["slug"] for item in group["available_services"]
    }

    listed = client.get("/api/groups?search=group-demo", headers=headers)
    assert listed.status_code == 200
    assert any(item["id"] == group["id"] for item in listed.json())

    roles = client.put(
        f"/api/groups/{group['id']}/roles",
        json={"roles": ["svc-group-demo-write"]},
        headers=headers,
    )
    assert roles.status_code == 200
    assert roles.json()["service_roles"] == ["svc-group-demo-write"]

    added = client.post(
        f"/api/groups/{group['id']}/members",
        json={"user_id": "user-viewer"},
        headers=headers,
    )
    assert added.status_code == 200
    assert [member["id"] for member in added.json()["members"]] == ["user-viewer"]

    removed = client.delete(
        f"/api/groups/{group['id']}/members/user-viewer",
        headers=headers,
    )
    assert removed.status_code == 200
    assert removed.json()["members"] == []

    deleted = client.delete(f"/api/groups/{group['id']}", headers=headers)
    assert deleted.status_code == 200

    audit = client.get("/api/audit?action=group.create", headers=headers)
    assert audit.status_code == 200
    assert audit.json()["total"] >= 1


def test_group_endpoints_are_admin_only(client, auth_headers, fake_admin_extended):
    denied = client.get(
        "/api/groups",
        headers=auth_headers(("vindegis-viewer",)),
    )
    assert denied.status_code == 403
