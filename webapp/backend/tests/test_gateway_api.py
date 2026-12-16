from pathlib import Path

import json
import os
import stat

import pytest

from app.config import Settings
from app.main import app
from app.services.gateway import CommandResult, GatewayManager, get_gateway_manager


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run(self, args, timeout):
        self.calls.append(args)
        if not self.results:
            raise AssertionError(f"unexpected command: {args}")
        return self.results.pop(0)


def ok(output=""):
    return CommandResult(0, output)


def make_manager(tmp_path: Path, results):
    settings = Settings(
        _env_file=None,
        gateway_routes_path=str(tmp_path / "routes.json"),
        gateway_container="gw-test",
        gateway_timeout_seconds=2,
        gateway_health_timeout_seconds=2,
    )
    return GatewayManager(settings=settings, runner=FakeRunner(results)), settings


def route_count(client, auth_headers):
    services = client.get("/api/services", headers=auth_headers(("vindegis-admin",))).json()
    return sum(1 for service in services if service["enabled"])


@pytest.fixture
def gateway_override(tmp_path):
    def install(results):
        manager, settings = make_manager(tmp_path, results)
        app.dependency_overrides[get_gateway_manager] = lambda: manager
        return manager, settings

    yield install
    app.dependency_overrides.pop(get_gateway_manager, None)


def test_validate_endpoint(client, auth_headers, gateway_override, tmp_path):
    gateway_override([ok("syntax ok")])
    expected = route_count(client, auth_headers)

    response = client.post(
        "/api/gateway/validate",
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["route_count"] == expected
    assert "syntax ok" in body["output"]


def test_apply_endpoint_success_and_audit(client, auth_headers, gateway_override, tmp_path):
    gateway_override([ok("syntax ok"), ok("reloaded"), ok("ok")])
    headers = auth_headers(("vindegis-admin",), sub="apply-user")
    expected = route_count(client, auth_headers)

    response = client.post("/api/gateway/apply", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["applied"] is True
    assert body["rolled_back"] is False
    assert body["health"] == "ok"
    written = json.loads((tmp_path / "routes.json").read_text(encoding="utf-8"))
    assert len(written) == expected

    audit = client.get(
        "/api/audit?actor=apply-user&action=gateway.apply&result=ok",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1


def test_apply_endpoint_reports_preserved_routes_and_audits_them(
    client, auth_headers, gateway_override, tmp_path
):
    path = tmp_path / "routes.json"
    path.write_text(
        json.dumps([{"name": "standalone-assets", "prefix": "/assets"}]),
        encoding="utf-8",
    )
    gateway_override([ok("syntax ok"), ok("reloaded"), ok("ok")])
    headers = auth_headers(("vindegis-admin",), sub="preserve-user")

    response = client.post("/api/gateway/apply", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["preserved_count"] == 1
    assert body["preserved_routes"] == ["standalone-assets"]

    audit = client.get(
        "/api/audit?actor=preserve-user&action=gateway.apply&result=ok",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1
    summary = audit.json()["items"][0]["summary"]
    assert summary["preserved_count"] == 1
    assert summary["preserved_routes"] == ["standalone-assets"]

    written = json.loads(path.read_text(encoding="utf-8"))
    assert "standalone-assets" in [entry["name"] for entry in written]
    manifest = json.loads((tmp_path / "routes.json.managed").read_text(encoding="utf-8"))
    assert "standalone-assets" not in manifest["names"]


def test_apply_endpoint_conflict_returns_409_and_audits(
    client, auth_headers, tmp_path
):
    from app.services.gateway import GatewayConflict

    class ConflictGateway:
        def apply(self, document):
            raise GatewayConflict(
                "panel routes conflict with unmanaged routes: alpha",
                conflicts=["alpha"],
            )

        def validate(self, document):
            raise GatewayConflict(
                "panel routes conflict with unmanaged routes: alpha",
                conflicts=["alpha"],
            )

    path = tmp_path / "routes.json"
    original = json.dumps([{"name": "alpha", "prefix": "/alpha"}])
    path.write_text(original, encoding="utf-8")
    app.dependency_overrides[get_gateway_manager] = lambda: ConflictGateway()
    try:
        response = client.post(
            "/api/gateway/apply",
            headers=auth_headers(("vindegis-admin",), sub="conflict-user"),
        )
        validate = client.post(
            "/api/gateway/validate",
            headers=auth_headers(("vindegis-admin",)),
        )
    finally:
        app.dependency_overrides.pop(get_gateway_manager, None)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "route_ownership_conflict"
    assert detail["conflicts"] == ["alpha"]
    assert path.read_text(encoding="utf-8") == original
    assert validate.status_code == 409
    assert validate.json()["detail"]["conflicts"] == ["alpha"]

    audit = client.get(
        "/api/audit?actor=conflict-user&action=gateway.apply&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1


def test_apply_endpoint_failure_rolls_back_and_audits(
    client, auth_headers, gateway_override, tmp_path
):
    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]\n', encoding="utf-8")
    gateway_override([CommandResult(1, "bad config"), ok("reloaded")])
    headers = auth_headers(("vindegis-admin",), sub="apply-fail-user")

    response = client.post("/api/gateway/apply", headers=headers)

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "gateway_apply_failed"
    assert detail["rolled_back"] is True
    assert "bad config" in detail["output"]
    assert path.read_text(encoding="utf-8") == '[{"name":"old"}]\n'

    audit = client.get(
        "/api/audit?actor=apply-fail-user&action=gateway.apply&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1


def test_gateway_mutations_are_admin_only(client, auth_headers):
    assert client.post(
        "/api/gateway/validate",
        headers=auth_headers(("vindegis-operator",)),
    ).status_code == 403
    assert client.post(
        "/api/gateway/apply",
        headers=auth_headers(("vindegis-viewer",)),
    ).status_code == 403


def test_gateway_status_reports_health_and_config(client, auth_headers, gateway_override):
    _, settings = gateway_override([ok("ok")])
    expected = route_count(client, auth_headers)

    response = client.get("/api/gateway/status", headers=auth_headers(("vindegis-viewer",)))

    assert response.status_code == 200
    body = response.json()
    assert body["container"] == "gw-test"
    assert body["config_file"] == settings.gateway_routes_path
    assert body["route_count"] == expected
    assert body["health"] == "ok"

def test_routes_file_mode_is_configurable(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX permissions are not enforced on Windows")
    settings = Settings(
        _env_file=None,
        gateway_routes_path=str(tmp_path / "routes.json"),
        gateway_routes_mode="0600",
    )
    manager = GatewayManager(settings=settings, runner=FakeRunner([]))
    path = tmp_path / "routes.json"
    manager._write_atomic(path, "{}\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
