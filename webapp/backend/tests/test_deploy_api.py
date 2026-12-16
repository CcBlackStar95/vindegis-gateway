import json
from pathlib import Path

import pytest

from app.config import Settings
from app.main import app
from app.services.deployer import CommandResult, Deployer, get_deployer


def service_payload(slug="deploy-demo"):
    return {
        "slug": slug,
        "name": f"Service {slug}",
        "image": "nginx:1.27",
        "internal_port": 8080,
        "route": {
            "prefix": f"/{slug}",
            "kind": "http",
            "upstream": "http://backend:8080",
            "roles": [f"svc-{slug}-read"],
        },
    }


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run(self, args, cwd, timeout=None):
        self.calls.append((args, cwd, timeout))
        if not self.results:
            raise AssertionError(f"unexpected command: {args}")
        return self.results.pop(0)


def ok(output=""):
    return CommandResult(0, output)


@pytest.fixture
def deploy_override(tmp_path):
    def install(results):
        settings = Settings(
            _env_file=None,
            service_root=str(tmp_path / "services"),
            service_network="test-services",
            docker_binary="docker",
            compose_timeout_seconds=2,
        )
        runner = FakeRunner(results)
        deployer = Deployer(settings=settings, runner=runner)
        app.dependency_overrides[get_deployer] = lambda: deployer
        return deployer, runner, settings

    yield install
    app.dependency_overrides.pop(get_deployer, None)


def create_service(client, auth_headers, slug, *, image="nginx:1.27"):
    body = service_payload(slug)
    body["image"] = image
    response = client.post(
        "/api/services",
        json=body,
        headers=auth_headers(("vindegis-admin",)),
    )
    assert response.status_code == 201, response.text
    return response.json()


def command_names(runner):
    return [call[0][call[0].index("--project-name") + 2 :] for call in runner.calls]


def test_deploy_success_writes_files_and_audits(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-ok")
    deployer, runner, settings = deploy_override(
        [
            ok("compose is valid"),
            ok(""),
            ok(""),
            ok("started"),
            ok(json.dumps([{"Name": "vindegis-deploy-ok", "State": "running", "Status": "Up"}])),
        ]
    )

    response = client.post(
        f"/api/services/{service['id']}/deploy",
        headers=auth_headers(("vindegis-operator",), sub="deploy-user"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "running"
    assert body["containers"][0]["Name"] == "vindegis-deploy-ok"
    directory = Path(settings.service_root) / "deploy-ok"
    assert (directory / "compose.yaml").exists()
    assert (directory / ".env").exists()
    assert any("config" in call[0] for call in runner.calls)

    audit = client.get(
        "/api/audit?actor=deploy-user&action=service.deploy&result=ok",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1


def test_deploy_commands_use_configured_compose_timeout(
    client, auth_headers, deploy_override
):
    service = create_service(client, auth_headers, "deploy-timeout")
    _, runner, settings = deploy_override(
        [
            ok("compose is valid"),
            ok(""),
            ok(""),
            ok("started"),
            ok(json.dumps([{"Name": "vindegis-deploy-timeout", "State": "running"}])),
        ]
    )

    response = client.post(
        f"/api/services/{service['id']}/deploy",
        headers=auth_headers(("vindegis-operator",)),
    )

    assert response.status_code == 200
    assert len(runner.calls) == 5
    assert all(call[2] == settings.compose_timeout_seconds for call in runner.calls)


def test_deploy_validation_failure_restores_files_and_audits(
    client, auth_headers, deploy_override
):
    service = create_service(client, auth_headers, "deploy-bad")
    _, _, settings = deploy_override([CommandResult(1, "bad compose")])
    directory = Path(settings.service_root) / "deploy-bad"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("old compose\n", encoding="utf-8")
    (directory / ".env").write_text("OLD=1\n", encoding="utf-8")

    response = client.post(
        f"/api/services/{service['id']}/deploy",
        headers=auth_headers(("vindegis-operator",), sub="deploy-bad-user"),
    )

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "compose_invalid"
    assert "bad compose" in detail["output"]
    assert (directory / "compose.yaml").read_text(encoding="utf-8") == "old compose\n"
    assert (directory / ".env").read_text(encoding="utf-8") == "OLD=1\n"

    audit = client.get(
        "/api/audit?actor=deploy-bad-user&action=service.deploy&result=error",
        headers=auth_headers(("vindegis-admin",)),
    )
    assert audit.json()["total"] == 1


def test_start_without_deploy_is_a_conflict(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-missing")
    deploy_override([])

    response = client.post(
        f"/api/services/{service['id']}/start",
        headers=auth_headers(("vindegis-operator",)),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_deployed"


def test_viewer_cannot_deploy(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-viewer")
    deploy_override([])

    response = client.post(
        f"/api/services/{service['id']}/deploy",
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 403


def test_status_reports_running_containers(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-status")
    deployer, _, _ = deploy_override(
        [ok(json.dumps([{"Name": "vindegis-deploy-status", "State": "running"}]))]
    )
    directory = Path(deployer.settings.service_root) / "deploy-status"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")

    response = client.get(
        f"/api/services/{service['id']}/status",
        headers=auth_headers(("vindegis-viewer",)),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["deployed"] is True
    assert body["state"] == "running"
    assert body["containers"][0]["Name"] == "vindegis-deploy-status"


def test_start_stop_restart_lifecycle(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-lifecycle")
    operator = auth_headers(("vindegis-operator",))
    deployer, _, settings = deploy_override([])
    directory = Path(settings.service_root) / "deploy-lifecycle"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")

    deployer.runner.results[:] = [
        ok("up"),
        ok(json.dumps([{"Name": "vindegis-deploy-lifecycle", "State": "running"}])),
    ]
    started = client.post(f"/api/services/{service['id']}/start", headers=operator)
    assert started.status_code == 200
    assert started.json()["state"] == "running"

    deployer.runner.calls.clear()
    deployer.runner.results[:] = [ok("stopped")]
    stopped = client.post(f"/api/services/{service['id']}/stop", headers=operator)
    assert stopped.status_code == 200
    assert stopped.json()["state"] == "stopped"
    assert command_names(deployer.runner) == [["stop"]]

    deployer.runner.results[:] = [
        ok("restarted"),
        ok(json.dumps([{"Name": "vindegis-deploy-lifecycle", "State": "running"}])),
    ]
    restarted = client.post(f"/api/services/{service['id']}/restart", headers=operator)
    assert restarted.status_code == 200
    assert restarted.json()["state"] == "running"


def test_logs_scrub_env_values(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-logs")
    admin = auth_headers(("vindegis-admin",))
    client.put(
        f"/api/services/{service['id']}/env",
        json={"vars": [{"key": "API_TOKEN", "value": "super-secret", "is_secret": True}]},
        headers=admin,
    )
    deployer, _, _ = deploy_override([ok("log line super-secret\n")])
    directory = Path(deployer.settings.service_root) / "deploy-logs"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")

    response = client.get(
        f"/api/services/{service['id']}/logs?tail=10",
        headers=auth_headers(("vindegis-operator",)),
    )

    assert response.status_code == 200
    output = response.json()["output"]
    assert "super-secret" not in output
    assert "***" in output


@pytest.mark.parametrize("action", ["deploy", "start", "stop", "restart", "status", "logs"])
def test_unmanaged_service_actions_return_not_managed(
    client, auth_headers, deploy_override, action
):
    service = create_service(client, auth_headers, f"unmanaged-{action}", image="")
    deployer, runner, _ = deploy_override([])
    headers = auth_headers(("vindegis-operator",))

    if action in ("deploy", "start", "stop", "restart"):
        response = client.post(f"/api/services/{service['id']}/{action}", headers=headers)
    else:
        response = client.get(f"/api/services/{service['id']}/{action}", headers=headers)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "not_managed"
    assert runner.calls == []


def test_managed_deploy_orders_stop_rm_up(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "deploy-order")
    deployer, runner, _ = deploy_override(
        [
            ok("compose is valid"),
            ok(""),
            ok(""),
            ok("started"),
            ok(json.dumps([{"Name": "vindegis-deploy-order", "State": "running"}])),
        ]
    )

    response = client.post(
        f"/api/services/{service['id']}/deploy",
        headers=auth_headers(("vindegis-operator",)),
    )

    assert response.status_code == 200
    assert command_names(runner) == [
        ["config", "-q"],
        ["stop", "deploy-order"],
        ["rm", "-f", "deploy-order"],
        ["up", "-d"],
        ["ps", "--format", "json"],
    ]


def test_delete_managed_destroys_with_down(client, auth_headers, deploy_override):
    from app.main import app
    from app.services.gateway import get_gateway_manager

    class StubManager:
        def apply(self, document):
            self.document = document

    service = create_service(client, auth_headers, "delete-managed")
    deployer, runner, settings = deploy_override([ok("down")])
    directory = Path(settings.service_root) / "delete-managed"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    app.dependency_overrides[get_gateway_manager] = lambda: StubManager()
    try:
        response = client.delete(
            f"/api/services/{service['id']}",
            headers=auth_headers(("vindegis-admin",)),
        )
    finally:
        app.dependency_overrides.pop(get_gateway_manager, None)

    assert response.status_code == 204
    assert command_names(runner) == [["down"]]
    assert not directory.exists()


def test_delete_unmanaged_does_not_touch_compose(client, auth_headers, deploy_override):
    from app.main import app
    from app.services.gateway import get_gateway_manager

    class StubManager:
        def apply(self, document):
            self.document = document

    service = create_service(client, auth_headers, "delete-unmanaged", image="")
    deployer, runner, settings = deploy_override([])
    directory = Path(settings.service_root) / "delete-unmanaged"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "keep.txt").write_text("keep\n", encoding="utf-8")
    app.dependency_overrides[get_gateway_manager] = lambda: StubManager()
    try:
        response = client.delete(
            f"/api/services/{service['id']}",
            headers=auth_headers(("vindegis-admin",)),
        )
    finally:
        app.dependency_overrides.pop(get_gateway_manager, None)

    assert response.status_code == 204
    assert runner.calls == []
    assert (directory / "keep.txt").read_text(encoding="utf-8") == "keep\n"

def test_update_to_unmanaged_destroys_container(client, auth_headers, deploy_override):
    service = create_service(client, auth_headers, "unmanage-demo")
    deployer, runner, settings = deploy_override([ok("down")])
    directory = Path(settings.service_root) / "unmanage-demo"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "compose.yaml").write_text("services: {}\n", encoding="utf-8")

    response = client.patch(
        f"/api/services/{service['id']}",
        json={"version": service["version"], "image": ""},
        headers=auth_headers(("vindegis-admin",)),
    )

    assert response.status_code == 200, response.text
    assert response.json()["managed"] is False
    assert command_names(runner) == [["down"]]
    assert not directory.exists()
