from datetime import datetime, timezone
from pathlib import Path

import pytest

import app.services.compose as compose_module
from app.config import Settings
from app.models.db import EnvVar, Service
from app.services import secrets
from app.services.compose import (
    ComposeError,
    deploy_dir,
    render_compose,
    render_env,
    validate_advanced_yaml,
    write_files,
)


def service(**overrides):
    body = {
        "slug": "compose-demo",
        "name": "Compose",
        "image": "nginx:1.27",
        "internal_port": 8080,
        "restart_policy": "unless-stopped",
        "prefix": "/compose-demo",
        "kind": "http",
        "upstream": "http://compose-demo:8080",
        "roles": "[]",
        "write_roles": "[]",
        "volumes": '["./data:/data"]',
        "advanced_yaml": "ulimits:\n  nofile:\n    soft: 1024\n    hard: 2048\nmem_limit: 512m\n",
    }
    body.update(overrides)
    return Service(**body)


def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        service_root=str(tmp_path / "services"),
        service_network="test-services",
        docker_binary="docker",
    )


def test_render_compose_rejects_empty_image(tmp_path):
    with pytest.raises(ComposeError) as caught:
        render_compose(service(image=""), settings(tmp_path))
    assert caught.value.field == "image"
    assert caught.value.message == "image is required for a managed service"

    with pytest.raises(ComposeError) as caught:
        render_compose(service(image="   "), settings(tmp_path))
    assert caught.value.field == "image"


def test_render_compose_golden(tmp_path):
    document = render_compose(service(), settings(tmp_path))

    assert document["name"] == "vindegis-compose-demo"
    definition = document["services"]["compose-demo"]
    assert definition["image"] == "nginx:1.27"
    assert definition["container_name"] == "vindegis-compose-demo"
    assert definition["networks"] == ["test-services"]
    assert definition["env_file"] == [".env"]
    assert definition["expose"] == ["8080"]
    assert definition["volumes"] == ["./data:/data"]
    assert definition["ulimits"]["nofile"]["hard"] == 2048
    assert definition["mem_limit"] == "512m"
    assert "ports" not in definition
    assert document["networks"] == {"test-services": {"external": True}}


@pytest.mark.parametrize(
    ("value", "field"),
    [
        ("privileged: true", "advanced_yaml"),
        ("network_mode: host", "advanced_yaml"),
        ("pid: host", "advanced_yaml"),
        ("ipc: host", "advanced_yaml"),
        ("devices:\n  - /dev/sda:/dev/xvda", "advanced_yaml"),
        ("cap_add:\n  - SYS_ADMIN", "advanced_yaml"),
        ("security_opt:\n  - seccomp=unconfined", "advanced_yaml"),
        ("build: .", "advanced_yaml"),
        ("configs:\n  - app_config", "advanced_yaml"),
        ("secrets:\n  - app_secret", "advanced_yaml"),
        ("ports:\n  - 8080:8080", "advanced_yaml"),
        ("volumes:\n  - /var/run/docker.sock:/var/run/docker.sock", "advanced_yaml"),
        ("services:\n  x: {}", "advanced_yaml"),
        ("not: [a: b", "advanced_yaml"),
        ("- a list", "advanced_yaml"),
    ],
)
def test_advanced_yaml_rejects_managed_and_dangerous_keys(value, field):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == field


def test_advanced_yaml_accepts_safe_fields():
    value = "ulimits:\n  nofile:\n    soft: 1024\n    hard: 2048\nread_only: true\n"
    assert validate_advanced_yaml(value) == value.strip()
    assert validate_advanced_yaml("") is None


def test_advanced_yaml_accepts_extra_environment_scalars():
    value = "environment:\n  FEATURE_FLAG: 'on'\n  WORKERS: 4\n  ENABLED: true\n"
    assert validate_advanced_yaml(value) == value.strip()


@pytest.mark.parametrize(
    "value",
    [
        "environment:\n  - A=1\n",
        "environment:\n  NESTED:\n    A: 1\n",
        "environment:\n  LIST: [a, b]\n",
        "environment:\n  bad-key: value\n",
        "environment:\n  1KEY: value\n",
    ],
)
def test_advanced_yaml_rejects_invalid_environment(value):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == "advanced_yaml.environment"


def test_advanced_yaml_rejects_environment_conflict_with_env_table():
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(
            "environment:\n  API_TOKEN: value\n  EXTRA: keep\n", {"API_TOKEN"}
        )
    assert caught.value.field == "advanced_yaml.environment"
    assert "API_TOKEN" in caught.value.message


def test_render_compose_includes_advanced_environment(tmp_path):
    document = render_compose(
        service(
            advanced_yaml=(
                "ulimits:\n  nofile:\n    soft: 1024\n    hard: 2048\n"
                "environment:\n  FEATURE_FLAG: 'on'\n  WORKERS: 4\n"
            )
        ),
        settings(tmp_path),
    )

    definition = document["services"]["compose-demo"]
    assert definition["environment"] == {"FEATURE_FLAG": "on", "WORKERS": 4}
    assert definition["ulimits"]["nofile"]["hard"] == 2048


def test_render_compose_escapes_interpolation(tmp_path):
    document = render_compose(
        service(command='sh -c "echo ${API_TOKEN}"', healthcheck="test $READY"),
        settings(tmp_path),
    )
    definition = document["services"]["compose-demo"]
    assert definition["command"] == 'sh -c "echo $${API_TOKEN}"'
    assert definition["healthcheck"]["test"][1] == "test $$READY"


def test_deploy_dir_contains_slug(tmp_path):
    root = tmp_path / "services"
    assert deploy_dir("ok", settings(tmp_path)).parent == root.resolve()
    with pytest.raises(ComposeError):
        deploy_dir("../escape", settings(tmp_path))


def test_deploy_dir_rejects_absolute_slug(tmp_path):
    root = tmp_path / "services"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(ComposeError) as caught:
        deploy_dir(str(outside), settings(tmp_path))
    assert caught.value.field == "slug"


def test_deploy_dir_rejects_symlink_escape(tmp_path):
    root = tmp_path / "services"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks in this environment")
    with pytest.raises(ComposeError) as caught:
        deploy_dir("linked", settings(tmp_path))
    assert caught.value.field == "slug"


def test_write_files_and_env_quoting(tmp_path):
    cfg = settings(tmp_path)
    envs = [
        EnvVar(
            service_id=1,
            key="TOKEN",
            value_encrypted=secrets.encrypt('s p#e$c"ial'),
            is_secret=True,
            updated_at=datetime.now(timezone.utc),
        ),
        EnvVar(
            service_id=1,
            key="MODE",
            value_encrypted=secrets.encrypt("prod"),
            is_secret=False,
            updated_at=datetime.now(timezone.utc),
        ),
    ]

    compose_path, env_path = write_files(service(), envs, cfg)

    assert compose_path.exists()
    assert env_path.exists()
    text = env_path.read_text(encoding="utf-8")
    assert "MODE=prod\n" in text
    assert 'TOKEN="s p#e\\$c\\"ial"' in text
    assert render_env(envs).startswith("MODE=prod\nTOKEN=")


@pytest.mark.parametrize(
    "value",
    [
        "1: value\n",
        "labels:\n  1: value\n",
        "labels:\n  app:\n    2: value\n",
    ],
    ids=["top-level", "nested", "nested-deeper"],
)
def test_advanced_yaml_rejects_non_string_mapping_keys(value):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == "advanced_yaml"


@pytest.mark.parametrize(
    "value",
    [
        "environment:\n  KEYS: !!set\n    A: null\n",
        "environment:\n  DATA: !!binary aGk=\n",
        "environment:\n  DAY: 2024-01-01\n",
        "environment:\n  WHEN: 2024-01-01T00:00:00Z\n",
    ],
    ids=["set", "bytes", "date", "datetime"],
)
def test_advanced_yaml_rejects_non_scalar_environment_values(value):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == "advanced_yaml.environment"


@pytest.mark.parametrize(
    ("value", "field"),
    [
        ("cap_drop: NET_RAW\n", "advanced_yaml.cap_drop"),
        ("depends_on: db\n", "advanced_yaml.depends_on"),
        ("expose: '8080'\n", "advanced_yaml.expose"),
        ("tmpfs: /tmp\n", "advanced_yaml.tmpfs"),
        ("extra_hosts: 'db:10.0.0.5'\n", "advanced_yaml.extra_hosts"),
        ("sysctls: 'net.ipv4.ip_forward=1'\n", "advanced_yaml.sysctls"),
        ("labels: 'app=web'\n", "advanced_yaml.labels"),
        ("healthcheck: 'true'\n", "advanced_yaml.healthcheck"),
        ("healthcheck:\n  - echo ok\n", "advanced_yaml.healthcheck"),
        ("healthcheck:\n  test: true\n", "advanced_yaml.healthcheck"),
        ("logging: 'json-file'\n", "advanced_yaml.logging"),
        ("logging:\n  - json-file\n", "advanced_yaml.logging"),
        ("logging:\n  driver: [json-file]\n", "advanced_yaml.logging"),
        ("ulimits: 'nofile'\n", "advanced_yaml.ulimits"),
        ("ulimits:\n  nofile: [1024]\n", "advanced_yaml.ulimits"),
        ("ulimits:\n  nofile:\n    soft: [1024]\n", "advanced_yaml.ulimits"),
        ("init: 'true'\n", "advanced_yaml.init"),
        ("read_only: 1\n", "advanced_yaml.read_only"),
        ("stdin_open: 'yes'\n", "advanced_yaml.stdin_open"),
        ("tty: []\n", "advanced_yaml.tty"),
        ("entrypoint:\n  - [sh]\n", "advanced_yaml.entrypoint"),
        ("entrypoint:\n  shell: sh\n", "advanced_yaml.entrypoint"),
        ("mem_limit:\n  - 512m\n", "advanced_yaml.mem_limit"),
    ],
)
def test_advanced_yaml_rejects_invalid_nested_shapes(value, field):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == field


@pytest.mark.parametrize(
    "value",
    [
        'extra_hosts:\n  - "host.docker.internal:host-gateway"\n',
        "extra_hosts:\n  host.docker.internal: host-gateway\n",
    ],
    ids=["list", "mapping"],
)
def test_advanced_yaml_rejects_extra_hosts_host_gateway(value):
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == "advanced_yaml.extra_hosts"
    assert "host-gateway" in caught.value.message


def test_advanced_yaml_accepts_supported_nested_shapes():
    value = (
        "cap_drop:\n"
        "  - NET_RAW\n"
        "depends_on:\n"
        "  db:\n"
        "    condition: service_started\n"
        "expose:\n"
        "  - 8081\n"
        "tmpfs:\n"
        "  /tmp: size=64m\n"
        "extra_hosts:\n"
        "  - 'db.internal:10.0.0.5'\n"
        "sysctls:\n"
        "  net.ipv4.tcp_syncookies: 1\n"
        "labels:\n"
        "  com.example.role: web\n"
        "healthcheck:\n"
        "  test: ['CMD', 'true']\n"
        "  interval: 10s\n"
        "  retries: 3\n"
        "logging:\n"
        "  driver: json-file\n"
        "  options:\n"
        "    max-size: 10m\n"
        "init: true\n"
        "read_only: false\n"
        "stdin_open: true\n"
        "tty: false\n"
        "entrypoint: ['/bin/sh', '-c']\n"
        "mem_limit: 512m\n"
    )
    assert validate_advanced_yaml(value) == value.strip()


def test_advanced_yaml_rejects_excessive_nesting():
    value = "labels: " + "{a: " * 64 + "x" + "}" * 64
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml(value)
    assert caught.value.field == "advanced_yaml"


@pytest.mark.parametrize("error", [RecursionError, MemoryError])
def test_advanced_yaml_converts_yaml_resource_errors(monkeypatch, error):
    def boom(*args, **kwargs):
        raise error()

    monkeypatch.setattr(compose_module.yaml, "safe_load", boom)
    with pytest.raises(ComposeError) as caught:
        validate_advanced_yaml("labels: {}\n")
    assert caught.value.field == "advanced_yaml"
    assert "nested" in caught.value.message or "large" in caught.value.message


@pytest.mark.parametrize(
    "advanced_yaml",
    [
        "privileged: true\n",
        "environment:\n  NESTED: [a, b]\n",
        "labels:\n  1: value\n",
    ],
    ids=["unsafe-key", "invalid-nested-shape", "non-string-key"],
)
def test_render_compose_revalidates_stored_advanced_yaml(tmp_path, advanced_yaml):
    with pytest.raises(ComposeError):
        render_compose(service(advanced_yaml=advanced_yaml), settings(tmp_path))


def test_render_compose_unions_advanced_expose_with_endpoint_ports(tmp_path):
    document = render_compose(
        service(advanced_yaml="expose:\n  - 9090\n  - 8080\n"),
        settings(tmp_path),
    )

    definition = document["services"]["compose-demo"]
    assert definition["expose"] == ["8080", "9090"]
