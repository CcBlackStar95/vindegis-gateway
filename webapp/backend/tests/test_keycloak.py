import threading

import pytest
from keycloak.exceptions import KeycloakGetError

from app.config import get_settings
from app.services import keycloak as keycloak_module
from app.services.keycloak import KeycloakError, KeycloakService


class FakeKeycloakAdmin:
    def __init__(self, users=None, realm_roles=None, user_roles=None):
        self.users = users or {}
        self.realm_roles = {
            name: {"id": f"role-{name}", "name": name}
            for name in (realm_roles or [])
        }
        self.user_roles = {user_id: set(roles) for user_id, roles in (user_roles or {}).items()}
        self.created = []
        self.assigned = []
        self.deleted = []
        self.fail_on = None
        self.fail_with = None

    def _maybe_fail(self, name):
        if self.fail_on == name:
            raise self.fail_with

    def get_users(self, query=None):
        self._maybe_fail("get_users")
        users = list(self.users.values())
        needle = (query or {}).get("search", "").lower()
        if needle:
            users = [
                user
                for user in users
                if needle in (user.get("username") or "").lower()
                or needle in (user.get("email") or "").lower()
            ]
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
        if name in self.realm_roles:
            if skip_exists:
                return None
            raise KeycloakGetError("exists", response_code=409, response_body=b"{}")
        role = {"id": f"role-{name}", "name": name}
        self.realm_roles[name] = role
        self.created.append(name)
        return role["id"]

    def get_realm_roles_of_user(self, user_id):
        self._maybe_fail("get_realm_roles_of_user")
        self.get_user(user_id)
        return [
            self.realm_roles[name]
            for name in sorted(self.user_roles.get(user_id, set()))
            if name in self.realm_roles
        ]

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


def fake_admin():
    return FakeKeycloakAdmin(
        users={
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
        },
        realm_roles=["vindegis-admin", "vindegis-operator", "vindegis-viewer", "svc-a-read", "svc-a-write"],
        user_roles={
            "user-viewer": {"vindegis-viewer", "svc-a-read"},
            "user-admin": {"vindegis-admin"},
        },
    )


def test_list_users_maps_fields_and_search():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    users = service.list_users("view")
    all_users = service.list_users()

    assert [user["username"] for user in users] == ["viewer"]
    assert users[0] == {
        "id": "user-viewer",
        "username": "viewer",
        "email": "viewer@example.test",
        "first_name": "Vera",
        "last_name": "Viewer",
        "enabled": True,
    }
    assert len(all_users) == 2


def test_set_service_roles_creates_missing_roles_and_assigns():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    result = service.set_service_roles("user-viewer", ["svc-new-read"])

    assert result["service_roles"] == ["svc-new-read"]
    assert result["panel_roles"] == ["vindegis-viewer"]
    assert result["added"] == ["svc-new-read"]
    assert result["removed"] == ["svc-a-read"]
    assert admin.created == ["svc-new-read"]
    assert admin.assigned == ["svc-new-read"]
    assert admin.deleted == ["svc-a-read"]
    assert "svc-new-read" in admin.user_roles["user-viewer"]
    assert "vindegis-viewer" in admin.user_roles["user-viewer"]


def test_set_service_roles_preserves_panel_and_non_service_roles():
    admin = fake_admin()
    admin.realm_roles["assets-reader"] = {"id": "role-assets-reader", "name": "assets-reader"}
    admin.user_roles["user-viewer"].add("assets-reader")
    service = KeycloakService(client=admin)

    result = service.set_service_roles(
        "user-viewer",
        ["svc-a-read", "svc-a-write", "svc-a-write"],
    )

    assert result["service_roles"] == ["svc-a-read", "svc-a-write"]
    assert result["panel_roles"] == ["vindegis-viewer"]
    assert result["added"] == ["svc-a-write"]
    assert result["removed"] == []
    assert "vindegis-viewer" in admin.user_roles["user-viewer"]
    assert "assets-reader" in admin.user_roles["user-viewer"]


def test_set_service_roles_can_clear_service_roles():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    result = service.set_service_roles("user-viewer", [])

    assert result["service_roles"] == []
    assert result["removed"] == ["svc-a-read"]
    assert admin.user_roles["user-viewer"] == {"vindegis-viewer"}


def test_get_user_roles_splits_service_and_panel_roles():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    result = service.get_user_roles("user-viewer")

    assert result == {
        "user_id": "user-viewer",
        "service_roles": ["svc-a-read"],
        "panel_roles": ["vindegis-viewer"],
    }


def test_unknown_user_maps_to_user_not_found():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    with pytest.raises(KeycloakError) as excinfo:
        service.get_user_roles("missing-user")

    assert excinfo.value.status_code == 404
    assert excinfo.value.code == "user_not_found"


def test_upstream_failure_maps_to_keycloak_unavailable():
    admin = fake_admin()
    admin.fail_on = "get_users"
    admin.fail_with = RuntimeError("boom")
    service = KeycloakService(client=admin)

    with pytest.raises(KeycloakError) as excinfo:
        service.list_users()

    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "keycloak_unavailable"


def test_not_configured_maps_to_503():
    service = KeycloakService()

    with pytest.raises(KeycloakError) as excinfo:
        service.list_users()

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "keycloak_not_configured"


@pytest.mark.parametrize(
    "desired",
    [
        ["vindegis-admin"],
        ["svc-a-read", "vindegis-viewer"],
        ["not-a-service-role"],
    ],
)
def test_set_service_roles_always_rejects_non_service_roles(desired):
    admin = fake_admin()
    service = KeycloakService(client=admin)

    with pytest.raises(KeycloakError) as excinfo:
        service.set_service_roles("user-viewer", desired)

    assert excinfo.value.status_code == 422
    assert excinfo.value.code == "invalid_service_role"
    assert admin.created == []
    assert admin.assigned == []
    assert admin.deleted == []
    assert admin.user_roles["user-viewer"] == {"vindegis-viewer", "svc-a-read"}


def test_set_service_roles_rejects_panel_role_even_if_allowlisted():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    with pytest.raises(KeycloakError):
        service.set_service_roles(
            "user-viewer", ["vindegis-admin"], allowed_roles={"vindegis-admin"}
        )

    assert admin.created == []
    assert admin.assigned == []
    assert admin.deleted == []
    assert admin.user_roles["user-viewer"] == {"vindegis-viewer", "svc-a-read"}


def test_set_service_roles_rejects_disallowed_role_before_side_effects():
    admin = fake_admin()
    service = KeycloakService(client=admin)

    with pytest.raises(KeycloakError) as excinfo:
        service.set_service_roles(
            "user-viewer", ["svc-a-write"], allowed_roles={"svc-a-read"}
        )

    assert excinfo.value.code == "invalid_service_role"
    assert admin.created == []
    assert admin.assigned == []
    assert admin.deleted == []
    assert "svc-a-write" not in admin.user_roles["user-viewer"]


def test_blocked_set_service_roles_does_not_block_client_or_list_users(monkeypatch):
    class BlockingKeycloakAdmin(FakeKeycloakAdmin):
        def __init__(self, started, release):
            super().__init__(
                users={
                    "user-viewer": {
                        "id": "user-viewer",
                        "username": "viewer",
                        "enabled": True,
                    }
                },
                realm_roles=["vindegis-viewer", "svc-a-read"],
                user_roles={"user-viewer": {"vindegis-viewer", "svc-a-read"}},
            )
            self.started = started
            self.release = release

        def get_realm_roles(self):
            self.started.set()
            assert self.release.wait(5)
            return super().get_realm_roles()

    monkeypatch.setenv("WEBAPP_KEYCLOAK_ADMIN_CLIENT_SECRET", "test-secret")
    get_settings.cache_clear()
    keycloak_module.reset_keycloak_admin()

    reader_admin = fake_admin()
    monkeypatch.setattr(
        keycloak_module, "_build_client", lambda settings: reader_admin
    )

    started = threading.Event()
    release = threading.Event()
    blocking = BlockingKeycloakAdmin(started, release)

    write_result: dict = {}

    def blocked_write():
        try:
            KeycloakService(client=blocking).set_service_roles(
                "user-viewer", ["svc-a-read"]
            )
        except BaseException as exc:  # pragma: no cover - surfaced below
            write_result["error"] = exc

    writer = threading.Thread(target=blocked_write, daemon=True)
    writer.start()
    assert started.wait(2), "set_service_roles never reached the network call"

    read_result: dict = {}
    done = threading.Event()

    def concurrent_read():
        try:
            client = keycloak_module.get_keycloak_client()
            read_result["users"] = KeycloakService(client=client).list_users()
        except BaseException as exc:  # pragma: no cover - surfaced below
            read_result["error"] = exc
        finally:
            done.set()

    reader = threading.Thread(target=concurrent_read, daemon=True)
    reader.start()
    try:
        assert done.wait(2), (
            "get_keycloak_client()/list_users() blocked behind set_service_roles"
        )
    finally:
        release.set()
        writer.join(5)
        reader.join(5)
        keycloak_module.reset_keycloak_admin()

    assert "error" not in write_result
    assert "error" not in read_result
    assert [user["username"] for user in read_result["users"]] == [
        "viewer",
        "admin",
    ]

def test_revoke_service_roles_removes_only_the_deleted_service():
    admin = fake_admin()
    admin.realm_roles["svc-b-read"] = {"id": "role-svc-b-read", "name": "svc-b-read"}
    admin.user_roles["user-viewer"].update({"svc-a-write", "svc-b-read"})
    service = KeycloakService(client=admin)

    removed = service.revoke_service_roles({"svc-a-read", "svc-a-write"})

    assert removed == ["svc-a-read", "svc-a-write"]
    assert admin.user_roles["user-viewer"] == {"vindegis-viewer", "svc-b-read"}
    assert admin.user_roles["user-admin"] == {"vindegis-admin"}
