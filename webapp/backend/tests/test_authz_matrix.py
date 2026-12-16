import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlmodel import Session

from app.config import Settings
from app.db import get_engine
from app.main import app
from app.models.db import Service
from app.services.deployer import DeployResult, StatusResult, get_deployer
from app.services.gateway import ApplyResult, TestResult as GatewayTestResult, get_gateway_manager
from app.services.keycloak import get_keycloak_admin

VIEWER = "vindegis-viewer"
OPERATOR = "vindegis-operator"
ADMIN = "vindegis-admin"

ROLE_RANK = {VIEWER: 1, OPERATOR: 2, ADMIN: 3}
LEVEL_ROLE = {"viewer": VIEWER, "operator": OPERATOR, "admin": ADMIN}

ROUTES = [
    ("GET", "/api/me", "viewer"),
    ("GET", "/api/presets", "viewer"),
    ("GET", "/api/audit", "viewer"),
    ("GET", "/api/services", "viewer"),
    ("POST", "/api/services", "admin"),
    ("GET", "/api/services/{service_id}", "viewer"),
    ("PATCH", "/api/services/{service_id}", "admin"),
    ("PUT", "/api/services/{service_id}/env", "admin"),
    ("POST", "/api/services/{service_id}/env/stack", "admin"),
    ("POST", "/api/services/{service_id}/deploy", "operator"),
    ("POST", "/api/services/{service_id}/start", "operator"),
    ("POST", "/api/services/{service_id}/stop", "operator"),
    ("POST", "/api/services/{service_id}/restart", "operator"),
    ("GET", "/api/services/{service_id}/status", "viewer"),
    ("GET", "/api/services/{service_id}/logs", "operator"),
    ("POST", "/api/gateway/validate", "admin"),
    ("POST", "/api/gateway/apply", "admin"),
    ("GET", "/api/gateway/status", "viewer"),
    ("GET", "/api/users", "admin"),
    ("GET", "/api/users/{user_id}/roles", "admin"),
    ("PUT", "/api/users/{user_id}/roles", "admin"),
    ("GET", "/api/settings", "admin"),
    ("DELETE", "/api/services/{service_id}", "admin"),
]


class RecordingDeployer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.calls: list[tuple] = []

    def paths(self, service: Service) -> tuple[Path, Path]:
        self.calls.append(("paths", service.slug))
        directory = Path(self.settings.service_root) / service.slug
        return directory / "compose.yaml", directory / ".env"

    def deploy(self, service: Service, envs) -> DeployResult:
        self.calls.append(("deploy", service.slug))
        return DeployResult(
            action="deploy",
            state="running",
            containers=[{"Name": f"vindegis-{service.slug}", "State": "running"}],
            output="deployed",
        )

    def start(self, service: Service) -> DeployResult:
        self.calls.append(("start", service.slug))
        return DeployResult(
            action="start",
            state="running",
            containers=[{"Name": f"vindegis-{service.slug}", "State": "running"}],
        )

    def stop(self, service: Service) -> DeployResult:
        self.calls.append(("stop", service.slug))
        return DeployResult(action="stop", state="stopped", containers=[])

    def destroy(self, service: Service) -> DeployResult:
        self.calls.append(("destroy", service.slug))
        return DeployResult(action="destroy", state="stopped", containers=[])

    def restart(self, service: Service) -> DeployResult:
        self.calls.append(("restart", service.slug))
        return DeployResult(
            action="restart",
            state="running",
            containers=[{"Name": f"vindegis-{service.slug}", "State": "running"}],
        )

    def status(self, service: Service) -> StatusResult:
        self.calls.append(("status", service.slug))
        return StatusResult(
            deployed=True,
            state="running",
            containers=[{"Name": f"vindegis-{service.slug}", "State": "running"}],
        )

    def logs(self, service: Service, envs, tail: int = 200) -> str:
        self.calls.append(("logs", service.slug, tail))
        return "fake log line\n"


class RecordingGateway:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.calls: list[tuple] = []

    def health(self) -> str:
        self.calls.append(("health",))
        return "ok"

    def validate(self, document: list[dict]) -> GatewayTestResult:
        self.calls.append(("validate", len(document)))
        return GatewayTestResult(valid=True, output="syntax ok")

    def apply(self, document: list[dict]) -> ApplyResult:
        self.calls.append(("apply", len(document)))
        return ApplyResult(
            applied=True,
            rolled_back=False,
            route_count=len(document),
            health="ok",
            backup=None,
            output="applied",
        )


class RecordingKeycloak:
    def __init__(self):
        self.calls: list[tuple] = []

    def list_users(self, search: str | None = None) -> list[dict]:
        self.calls.append(("list_users", search))
        return [
            {
                "id": "kc-user-1",
                "username": "kcuser",
                "email": "kcuser@example.test",
                "first_name": "Kai",
                "last_name": "User",
                "enabled": True,
            }
        ]

    def get_user_roles(self, user_id: str) -> dict:
        self.calls.append(("get_user_roles", user_id))
        return {
            "user_id": user_id,
            "service_roles": [],
            "panel_roles": [VIEWER],
        }

    def set_service_roles(
        self,
        user_id: str,
        desired_roles: list[str],
        *,
        allowed_roles: set[str] | None = None,
    ) -> dict:
        self.calls.append(("set_service_roles", user_id, tuple(desired_roles)))
        return {
            "user_id": user_id,
            "service_roles": sorted(desired_roles),
            "panel_roles": [],
            "added": [],
            "removed": [],
        }

    def revoke_service_roles(self, roles: set[str]) -> list[str]:
        self.calls.append(("revoke_service_roles", sorted(roles)))
        return sorted(roles)


@dataclass
class ExternalFakes:
    deployer: RecordingDeployer
    gateway: RecordingGateway
    keycloak: RecordingKeycloak

    def clear(self) -> None:
        self.deployer.calls.clear()
        self.gateway.calls.clear()
        self.keycloak.calls.clear()

    def assert_untouched(self) -> None:
        assert self.deployer.calls == []
        assert self.gateway.calls == []
        assert self.keycloak.calls == []


@pytest.fixture(autouse=True)
def external_fakes(tmp_path, monkeypatch):
    monkeypatch.setattr("app.api.presets.preset_service.list_presets", lambda: [])
    deployer = RecordingDeployer(
        Settings(
            _env_file=None,
            service_root=str(tmp_path / "services"),
            compose_timeout_seconds=2,
        )
    )
    gateway = RecordingGateway(
        Settings(
            _env_file=None,
            gateway_routes_path=str(tmp_path / "gateway" / "routes.json"),
            gateway_container="vindegis-gw-test",
            gateway_timeout_seconds=2,
            gateway_health_timeout_seconds=2,
        )
    )
    keycloak = RecordingKeycloak()
    app.dependency_overrides[get_deployer] = lambda: deployer
    app.dependency_overrides[get_gateway_manager] = lambda: gateway
    app.dependency_overrides[get_keycloak_admin] = lambda: keycloak
    try:
        yield ExternalFakes(deployer=deployer, gateway=gateway, keycloak=keycloak)
    finally:
        app.dependency_overrides.pop(get_deployer, None)
        app.dependency_overrides.pop(get_gateway_manager, None)
        app.dependency_overrides.pop(get_keycloak_admin, None)


def unique_slug(prefix: str = "az") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def service_payload(slug: str) -> dict:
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


def create_service(client, auth_headers, prefix: str = "az") -> dict:
    slug = unique_slug(prefix)
    response = client.post(
        "/api/services",
        json=service_payload(slug),
        headers=auth_headers((ADMIN,)),
    )
    assert response.status_code == 201, response.text
    return response.json()


def resolve(path: str, service: dict, user_id: str = "kc-user-1") -> str:
    return path.format(service_id=service["id"], user_id=user_id)


def request_body(client, auth_headers, method: str, template: str, service: dict):
    if method == "POST" and template == "/api/services":
        return service_payload(unique_slug("aznew"))
    if method == "PATCH" and template == "/api/services/{service_id}":
        current = client.get(
            resolve(template, service), headers=auth_headers((ADMIN,))
        ).json()
        return {"version": current["version"], "name": "renamed"}
    if method == "PUT" and template == "/api/services/{service_id}/env":
        return {"vars": []}
    if method == "PUT" and template == "/api/users/{user_id}/roles":
        return {"roles": []}
    return None


def expected_success_status(method: str, template: str) -> int:
    if method == "POST" and template == "/api/services":
        return 201
    if method == "DELETE":
        return 204
    if template == "/api/services/{service_id}/env/stack":
        return 409
    return 200


def send(client, method: str, path: str, headers: dict | None, body=None):
    kwargs = {}
    if headers is not None:
        kwargs["headers"] = headers
    if body is not None:
        kwargs["json"] = body
    return client.request(method, path, **kwargs)


def test_public_endpoints_are_reachable_without_auth(client, external_fakes):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] in {"ok", "degraded"}

    schema = client.get("/api/openapi.json")
    assert schema.status_code == 200
    assert "/api/services" in schema.json()["paths"]

    external_fakes.assert_untouched()


def test_every_protected_route_rejects_a_missing_token(client, auth_headers, external_fakes):
    service = create_service(client, auth_headers, "azmiss")
    external_fakes.clear()

    for method, template, _ in ROUTES:
        path = resolve(template, service)
        body = request_body(client, auth_headers, method, template, service)
        response = send(client, method, path, None, body)
        assert response.status_code == 401, f"{method} {path}: {response.text}"
        assert response.json()["detail"]["code"] == "missing_token"

    external_fakes.assert_untouched()


@pytest.mark.parametrize("role", [VIEWER, OPERATOR, ADMIN])
def test_panel_role_matrix(client, auth_headers, external_fakes, role):
    service = create_service(client, auth_headers, "azmatrix")
    rank = ROLE_RANK[role]
    allowed = [route for route in ROUTES if rank >= ROLE_RANK[LEVEL_ROLE[route[2]]]]
    forbidden = [route for route in ROUTES if rank < ROLE_RANK[LEVEL_ROLE[route[2]]]]

    for method, template, _ in allowed:
        path = resolve(template, service)
        body = request_body(client, auth_headers, method, template, service)
        response = send(client, method, path, auth_headers((role,)), body)
        assert response.status_code == expected_success_status(method, template), (
            f"{role} should be allowed: {method} {path}: {response.text}"
        )

    external_fakes.clear()

    for method, template, minimum in forbidden:
        path = resolve(template, service)
        body = request_body(client, auth_headers, method, template, service)
        response = send(client, method, path, auth_headers((role,)), body)
        assert response.status_code == 403, f"{role} should be denied: {method} {path}"
        detail = response.json()["detail"]
        assert detail["code"] == "forbidden"
        assert detail["required_roles"] == [LEVEL_ROLE[minimum]]

    external_fakes.assert_untouched()


@pytest.mark.parametrize("requested", [ADMIN, "svc-does-not-exist-read"])
def test_role_assignment_rejects_panel_and_unknown_service_roles(
    client, auth_headers, external_fakes, requested
):
    create_service(client, auth_headers, "azroles")
    external_fakes.clear()

    response = client.put(
        "/api/users/kc-user-1/roles",
        json={"roles": [requested]},
        headers=auth_headers((ADMIN,)),
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "unknown_service_role"
    assert detail["roles"] == [requested]
    external_fakes.assert_untouched()


def test_denied_request_writes_authz_audit_and_admin_delete_removes_service(
    client, auth_headers, external_fakes
):
    service = create_service(client, auth_headers, "azaudit")
    actor = f"denied-{uuid.uuid4().hex[:10]}"
    external_fakes.clear()

    denied = client.post(
        "/api/services",
        json=service_payload(unique_slug("azdeny")),
        headers=auth_headers((VIEWER,), sub=actor),
    )
    assert denied.status_code == 403
    external_fakes.assert_untouched()

    audit = client.get(
        f"/api/audit?actor={actor}&action=authz.denied&result=error",
        headers=auth_headers((ADMIN,)),
    )
    assert audit.status_code == 200
    page = audit.json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["target_type"] == "endpoint"
    assert item["target_id"] == "POST /api/services"
    assert item["summary"]["required_roles"] == [ADMIN]
    assert item["summary"]["held_roles"] == [VIEWER]

    deleted = client.delete(
        f"/api/services/{service['id']}",
        headers=auth_headers((ADMIN,)),
    )
    assert deleted.status_code == 204
    assert client.get(
        f"/api/services/{service['id']}", headers=auth_headers((ADMIN,))
    ).status_code == 404

    with Session(get_engine()) as session:
        assert session.get(Service, service["id"]) is None


def test_viewer_can_read_any_service_but_cannot_mutate_it(
    client, auth_headers, external_fakes
):
    first = create_service(client, auth_headers, "azidor")
    second = create_service(client, auth_headers, "azidor")
    viewer = auth_headers((VIEWER,))

    for service in (first, second):
        response = client.get(f"/api/services/{service['id']}", headers=viewer)
        assert response.status_code == 200
        assert response.json()["slug"] == service["slug"]

    external_fakes.clear()
    mutation_bodies = [
        ("PATCH", f"/api/services/{first['id']}", {"version": first["version"], "name": "hijacked"}),
        ("PUT", f"/api/services/{first['id']}/env", {"vars": []}),
        ("POST", f"/api/services/{first['id']}/deploy", None),
        ("DELETE", f"/api/services/{first['id']}", None),
    ]
    for method, path, body in mutation_bodies:
        response = send(client, method, path, viewer, body)
        assert response.status_code == 403, f"{method} {path}"
        assert response.json()["detail"]["code"] == "forbidden"

    external_fakes.assert_untouched()

    unchanged = client.get(
        f"/api/services/{first['id']}", headers=auth_headers((ADMIN,))
    )
    assert unchanged.status_code == 200
    body = unchanged.json()
    assert body["name"] == first["name"]
    assert body["version"] == first["version"]
