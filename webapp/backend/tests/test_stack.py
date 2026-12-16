from pathlib import Path

import pytest
import yaml

from app.config import Settings
from app.models.db import EnvVar, Service
from app.services import catalog, secrets
from app.services.process import CommandResult
from app.services.stack import StackError, StackManager, get_stack_manager


class FakeRunner:
    def __init__(self, result: CommandResult | None = None):
        self.result = result or CommandResult(0, "applied")
        self.calls: list[tuple[list[str], Path]] = []

    def run(self, args, cwd, timeout=None):
        self.calls.append((list(args), Path(cwd)))
        return self.result


def service(**overrides):
    body = {
        "slug": "minio",
        "name": "MinIO",
        "image": "",
        "internal_port": 9001,
        "prefix": "/minio",
        "kind": "http",
        "upstream": "http://minio:9001",
        "roles": "[]",
        "write_roles": "[]",
    }
    body.update(overrides)
    return Service(**body)


def settings(tmp_path: Path, stack_file: Path | None = None) -> Settings:
    return Settings(
        _env_file=None,
        service_root=str(tmp_path / "services"),
        stack_compose_file=str(stack_file) if stack_file else "",
        stack_project_dir=str(tmp_path),
        stack_project="vindegis-dev",
    )


def write_stack(tmp_path: Path, body: dict) -> Path:
    path = tmp_path / "docker-compose.yml"
    path.write_text(yaml.safe_dump(body), encoding="utf-8")
    return path


def envs() -> list[EnvVar]:
    return [
        EnvVar(
            service_id=1,
            key="MINIO_ROOT_USER",
            value_encrypted=secrets.encrypt("ADMIN"),
        )
    ]


def test_service_names_and_stack_flag(tmp_path):
    stack = write_stack(
        tmp_path,
        {
            "name": "vindegis-dev",
            "services": {
                "minio": {"image": "minio/minio", "volumes": ["data:/data"]},
                "build-only": {"build": "."},
            },
        },
    )
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())

    assert manager.configured() is True
    assert manager.service_names() == {"minio"}
    assert manager.is_stack_service("minio") is True
    assert manager.is_stack_service("missing") is False
    assert manager.is_stack_service("build-only") is False


def test_apply_env_writes_override_and_recreates_only_target(tmp_path):
    stack = write_stack(
        tmp_path,
        {
            "name": "vindegis-dev",
            "services": {
                "minio": {
                    "image": "minio/minio",
                    "volumes": ["minio-data:/data"],
                }
            },
        },
    )
    runner = FakeRunner(CommandResult(0, "container recreated"))
    manager = StackManager(settings=settings(tmp_path, stack), runner=runner)

    result = manager.apply_env(service(), envs())

    assert result.target == "minio"
    assert result.output == "container recreated"
    assert len(runner.calls) == 1
    args, cwd = runner.calls[0]
    assert cwd == tmp_path
    assert args[0] == "-f"
    assert args[1] == str(stack.resolve())
    assert args[2] == "-f"
    assert args[4:8] == ["--project-directory", str(tmp_path), "--project-name", "vindegis-dev"]
    assert args[8:] == ["up", "-d", "--no-deps", "--no-build", "minio"]

    override = Path(args[3])
    assert override.parent == Path(tmp_path) / "services" / ".stack"
    written = yaml.safe_load(override.read_text(encoding="utf-8"))
    assert written == {
        "services": {"minio": {"environment": {"MINIO_ROOT_USER": "ADMIN"}}}
    }


def test_apply_env_rejects_managed_service(tmp_path):
    stack = write_stack(tmp_path, {"services": {"minio": {"image": "minio/minio"}}})
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(image="minio/minio"), envs())

    assert caught.value.code == "managed_service"
    assert caught.value.status_code == 409


def test_apply_env_requires_configuration(tmp_path):
    manager = StackManager(settings=settings(tmp_path), runner=FakeRunner())

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(), envs())

    assert caught.value.code == "stack_not_configured"
    assert manager.configured() is False
    assert manager.service_names() == set()


def test_apply_env_rejects_missing_service(tmp_path):
    stack = write_stack(tmp_path, {"services": {"other": {"image": "other"}}})
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(), envs())

    assert caught.value.code == "stack_service_not_found"
    assert caught.value.status_code == 404


def test_apply_env_rejects_build_service(tmp_path):
    stack = write_stack(
        tmp_path, {"services": {"minio": {"build": ".", "image": "minio/minio"}}}
    )
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(), envs())

    assert caught.value.code == "stack_build_unsupported"


@pytest.mark.parametrize(
    "volumes",
    [
        ["./data:/data"],
        ["/host/data:/data"],
        [{"type": "bind", "source": "./data", "target": "/data"}],
    ],
)
def test_apply_env_rejects_host_binds(tmp_path, volumes):
    stack = write_stack(
        tmp_path, {"services": {"minio": {"image": "minio/minio", "volumes": volumes}}}
    )
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(), envs())

    assert caught.value.code == "stack_bind_unsupported"
    assert caught.value.status_code == 409


def test_apply_env_reports_compose_failure_with_scrubbed_output(tmp_path):
    stack = write_stack(tmp_path, {"services": {"minio": {"image": "minio/minio"}}})
    runner = FakeRunner(CommandResult(1, "failed with ADMIN"))
    manager = StackManager(settings=settings(tmp_path, stack), runner=runner)

    with pytest.raises(StackError) as caught:
        manager.apply_env(service(), envs())

    assert caught.value.code == "stack_apply_failed"
    assert caught.value.status_code == 502
    assert "ADMIN" not in caught.value.output
    assert "***" in caught.value.output


def test_service_out_marks_unmanaged_stack_services():
    assert catalog.to_service_out(service(), {"minio"}).stack_service is True
    assert catalog.to_service_out(service(), {"other"}).stack_service is False
    assert catalog.to_service_out(service(image="minio/minio"), {"minio"}).stack_service is False
    assert catalog.to_service_out(service()).stack_service is False


def test_api_apply_stack_env(client, auth_headers, tmp_path):
    from app.main import app

    admin = auth_headers(("vindegis-admin",))
    stack = write_stack(tmp_path, {"services": {"stack-demo": {"image": "demo:1"}}})
    manager = StackManager(
        settings=settings(tmp_path, stack),
        runner=FakeRunner(CommandResult(0, "stack applied")),
    )
    created = client.post(
        "/api/services",
        json={
            "slug": "stack-demo",
            "name": "Stack demo",
            "image": "",
            "internal_port": 8080,
            "route": {
                "prefix": "/stack-demo",
                "kind": "http",
                "upstream": "http://stack-demo:8080",
                "roles": ["svc-stack-demo-read"],
            },
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    service_id = created.json()["id"]
    saved = client.put(
        f"/api/services/{service_id}/env",
        json={"vars": [{"key": "DEMO_VALUE", "value": "one", "is_secret": False}]},
        headers=admin,
    )
    assert saved.status_code == 200, saved.text

    app.dependency_overrides[get_stack_manager] = lambda: manager
    try:
        response = client.post(f"/api/services/{service_id}/env/stack", headers=admin)
    finally:
        app.dependency_overrides.pop(get_stack_manager, None)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target"] == "stack-demo"
    assert body["output"] == "stack applied"


def test_api_apply_stack_env_requires_admin(client, auth_headers, tmp_path):
    from app.main import app

    admin = auth_headers(("vindegis-admin",))
    stack = write_stack(tmp_path, {"services": {"stack-auth": {"image": "demo:1"}}})
    manager = StackManager(settings=settings(tmp_path, stack), runner=FakeRunner())
    created = client.post(
        "/api/services",
        json={
            "slug": "stack-auth",
            "name": "Stack auth",
            "image": "",
            "internal_port": 8080,
            "route": {
                "prefix": "/stack-auth",
                "kind": "http",
                "upstream": "http://stack-auth:8080",
                "roles": ["svc-stack-auth-read"],
            },
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    service_id = created.json()["id"]

    app.dependency_overrides[get_stack_manager] = lambda: manager
    try:
        response = client.post(
            f"/api/services/{service_id}/env/stack",
            headers=auth_headers(("vindegis-operator",)),
        )
    finally:
        app.dependency_overrides.pop(get_stack_manager, None)

    assert response.status_code == 403, response.text

def test_remove_override(tmp_path):
    manager = StackManager(settings=settings(tmp_path), runner=FakeRunner())
    path = tmp_path / "services" / ".stack" / "minio.env.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("services: {}\n", encoding="utf-8")

    assert manager.remove_override("minio") is True
    assert not path.exists()
    assert manager.remove_override("minio") is False
