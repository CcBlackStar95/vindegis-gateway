import json
import os
import re
import uuid
from pathlib import Path

import yaml

from app.config import Settings, get_settings
from app.models.db import EnvVar, Service
from app.services import secrets
from app.services.endpoints import service_endpoints

ALLOWED_ADVANCED_KEYS = {
    "cap_drop",
    "cpus",
    "depends_on",
    "entrypoint",
    "environment",
    "expose",
    "extra_hosts",
    "healthcheck",
    "init",
    "labels",
    "logging",
    "mem_limit",
    "platform",
    "read_only",
    "shm_size",
    "stdin_open",
    "stop_grace_period",
    "stop_signal",
    "sysctls",
    "tmpfs",
    "tty",
    "ulimits",
    "user",
    "working_dir",
}
DOTENV_SAFE = re.compile(r"^[A-Za-z0-9_./:@%+,-]*$")
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
MAX_ADVANCED_DEPTH = 32
BOOL_FIELDS = frozenset({"init", "read_only", "stdin_open", "tty"})
SCALAR_FIELDS = frozenset(
    {
        "cpus",
        "mem_limit",
        "platform",
        "shm_size",
        "stop_grace_period",
        "stop_signal",
        "user",
        "working_dir",
    }
)
HEALTHCHECK_FIELDS = frozenset(
    {
        "test",
        "interval",
        "timeout",
        "retries",
        "start_period",
        "start_interval",
        "disable",
    }
)
LOGGING_FIELDS = frozenset({"driver", "options"})


class ComposeError(ValueError):
    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field


class EnvConflictError(ComposeError):
    def __init__(self, keys: list[str], field: str = "advanced_yaml.environment"):
        names = ", ".join(sorted(keys))
        super().__init__(
            f"environment keys are already managed by the Environment tab: {names}",
            field,
        )
        self.keys = sorted(keys)


def _is_scalar(value) -> bool:
    """A YAML scalar that is safe to pass through to Compose interpolation."""
    return value is None or isinstance(value, (str, int, float, bool))


def _load_advanced_yaml(value: str):
    try:
        return yaml.safe_load(value)
    except yaml.YAMLError as exc:
        raise ComposeError(f"advanced_yaml is not valid YAML: {exc}", "advanced_yaml") from exc
    except (RecursionError, MemoryError) as exc:
        raise ComposeError(
            "advanced_yaml is too deeply nested or too large", "advanced_yaml"
        ) from exc


def _validate_mapping_keys(value, depth: int = 0, seen: set[int] | None = None) -> None:
    """Reject non-string mapping keys and pathological nesting everywhere."""
    if depth > MAX_ADVANCED_DEPTH:
        raise ComposeError("advanced_yaml nesting is too deep", "advanced_yaml")
    if seen is None:
        seen = set()
    if isinstance(value, dict):
        if id(value) in seen:
            return
        seen.add(id(value))
        for key, item in value.items():
            if not isinstance(key, str):
                raise ComposeError(
                    "advanced_yaml mapping keys must be strings", "advanced_yaml"
                )
            _validate_mapping_keys(item, depth + 1, seen)
    elif isinstance(value, list):
        if id(value) in seen:
            return
        seen.add(id(value))
        for item in value:
            _validate_mapping_keys(item, depth + 1, seen)


def _validate_collection(
    value, field: str, *, list_item: str = "scalar", mapping_value: str = "scalar"
) -> None:
    if isinstance(value, list):
        for index, item in enumerate(value):
            if list_item == "str":
                ok = isinstance(item, str) and bool(item)
            elif list_item == "port":
                ok = isinstance(item, str) or (
                    isinstance(item, int) and not isinstance(item, bool)
                )
            else:
                ok = _is_scalar(item)
            if not ok:
                raise ComposeError(
                    f"{field}[{index}] must be a {'string' if list_item == 'str' else 'scalar value'}",
                    field,
                )
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if mapping_value == "scalar_or_mapping" and isinstance(item, dict):
                for nested_key, nested_item in item.items():
                    if not _is_scalar(nested_item):
                        raise ComposeError(
                            f"{field}.{key}.{nested_key} must be a scalar value", field
                        )
                continue
            if not _is_scalar(item):
                raise ComposeError(f"{field}.{key} must be a scalar value", field)
        return
    raise ComposeError(f"{field} must be a list or mapping", field)


def _reject_host_gateway(value, field: str) -> None:
    entries: list[str] = []
    if isinstance(value, list):
        entries = [item for item in value if isinstance(item, str)]
    elif isinstance(value, dict):
        entries = [key for key in value if isinstance(key, str)]
        entries.extend(item for item in value.values() if isinstance(item, str))
    for entry in entries:
        if "host-gateway" in entry.lower():
            raise ComposeError(
                "advanced_yaml.extra_hosts must not use host-gateway", field
            )


def _advanced_environment(document: dict) -> dict:
    environment = document.get("environment")
    if environment is None:
        return {}
    if not isinstance(environment, dict):
        raise ComposeError(
            "advanced_yaml.environment must be a mapping of variable names to values",
            "advanced_yaml.environment",
        )
    for key, value in environment.items():
        if not isinstance(key, str) or not ENV_KEY_RE.match(key):
            raise ComposeError(
                f"advanced_yaml.environment key {key!r} must match [A-Za-z_][A-Za-z0-9_]*",
                "advanced_yaml.environment",
            )
        if not _is_scalar(value):
            raise ComposeError(
                f"advanced_yaml.environment.{key} must be a scalar value",
                "advanced_yaml.environment",
            )
    return environment


def _advanced_healthcheck(document: dict) -> None:
    value = document.get("healthcheck")
    if value is None:
        return
    field = "advanced_yaml.healthcheck"
    if not isinstance(value, dict):
        raise ComposeError(f"{field} must be a mapping", field)
    unknown = set(value) - HEALTHCHECK_FIELDS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ComposeError(f"{field} contains unsupported keys: {names}", field)
    for key, item in value.items():
        subfield = f"{field}.{key}"
        if key == "test":
            if isinstance(item, str):
                continue
            if isinstance(item, list) and all(_is_scalar(entry) for entry in item):
                continue
            raise ComposeError(f"{subfield} must be a string or a list of scalars", field)
        if key in ("interval", "timeout", "start_period", "start_interval"):
            if isinstance(item, bool) or not isinstance(item, (str, int)):
                raise ComposeError(f"{subfield} must be a scalar duration", field)
        elif key == "retries":
            if isinstance(item, bool) or not isinstance(item, int):
                raise ComposeError(f"{subfield} must be an integer", field)
        elif key == "disable":
            if not isinstance(item, bool):
                raise ComposeError(f"{subfield} must be a boolean", field)


def _advanced_logging(document: dict) -> None:
    value = document.get("logging")
    if value is None:
        return
    field = "advanced_yaml.logging"
    if not isinstance(value, dict):
        raise ComposeError(f"{field} must be a mapping", field)
    unknown = set(value) - LOGGING_FIELDS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ComposeError(f"{field} contains unsupported keys: {names}", field)
    driver = value.get("driver")
    if driver is not None and not isinstance(driver, str):
        raise ComposeError(f"{field}.driver must be a string", field)
    options = value.get("options")
    if options is not None:
        if not isinstance(options, dict):
            raise ComposeError(f"{field}.options must be a mapping", field)
        for key, item in options.items():
            if not _is_scalar(item):
                raise ComposeError(f"{field}.options.{key} must be a scalar value", field)


def _advanced_ulimits(document: dict) -> None:
    value = document.get("ulimits")
    if value is None:
        return
    field = "advanced_yaml.ulimits"
    if isinstance(value, bool):
        raise ComposeError(f"{field} must be an integer or a mapping", field)
    if isinstance(value, int):
        return
    if not isinstance(value, dict):
        raise ComposeError(f"{field} must be an integer or a mapping", field)
    for name, limit in value.items():
        if isinstance(limit, bool):
            raise ComposeError(f"{field}.{name} must be an integer or a mapping", field)
        if isinstance(limit, int):
            continue
        if not isinstance(limit, dict):
            raise ComposeError(f"{field}.{name} must be an integer or a mapping", field)
        unknown = set(limit) - {"soft", "hard"}
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ComposeError(f"{field}.{name} contains unsupported keys: {names}", field)
        for key, item in limit.items():
            if not _is_scalar(item):
                raise ComposeError(f"{field}.{name}.{key} must be a scalar value", field)


def _validate_advanced_document(document: dict) -> dict:
    _validate_mapping_keys(document)
    unknown = set(document) - ALLOWED_ADVANCED_KEYS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ComposeError(
            f"advanced_yaml contains fields that are managed by the panel: {names}",
            "advanced_yaml",
        )

    environment = _advanced_environment(document)

    collections = {
        "cap_drop": ("str", "scalar"),
        "depends_on": ("str", "scalar_or_mapping"),
        "expose": ("port", "scalar"),
        "tmpfs": ("str", "scalar"),
        "extra_hosts": ("str", "scalar"),
        "sysctls": ("str", "scalar"),
        "labels": ("str", "scalar"),
    }
    for key, (list_item, mapping_value) in collections.items():
        if key not in document:
            continue
        field = f"advanced_yaml.{key}"
        _validate_collection(
            document[key], field, list_item=list_item, mapping_value=mapping_value
        )
        if key == "extra_hosts":
            _reject_host_gateway(document[key], field)

    _advanced_healthcheck(document)
    _advanced_logging(document)
    _advanced_ulimits(document)

    for key in BOOL_FIELDS:
        if key in document and not isinstance(document[key], bool):
            raise ComposeError(f"advanced_yaml.{key} must be a boolean", f"advanced_yaml.{key}")

    for key in SCALAR_FIELDS:
        if key in document and not _is_scalar(document[key]):
            raise ComposeError(f"advanced_yaml.{key} must be a scalar value", f"advanced_yaml.{key}")

    if "entrypoint" in document:
        entrypoint = document["entrypoint"]
        if isinstance(entrypoint, str):
            pass
        elif isinstance(entrypoint, list):
            if not all(_is_scalar(item) for item in entrypoint):
                raise ComposeError(
                    "advanced_yaml.entrypoint must be a string or a list of scalars",
                    "advanced_yaml.entrypoint",
                )
        else:
            raise ComposeError(
                "advanced_yaml.entrypoint must be a string or a list of scalars",
                "advanced_yaml.entrypoint",
            )

    return environment


def validate_advanced_yaml(
    value: str | None, managed_env_keys: set[str] | None = None
) -> str | None:
    if value is None or not value.strip():
        return None
    if len(value) > 20000:
        raise ComposeError("advanced_yaml must be at most 20000 characters", "advanced_yaml")
    try:
        document = _load_advanced_yaml(value)
        if document is None:
            return None
        if not isinstance(document, dict):
            raise ComposeError(
                "advanced_yaml must be a mapping of compose service fields", "advanced_yaml"
            )
        environment = _validate_advanced_document(document)
    except (RecursionError, MemoryError) as exc:
        raise ComposeError(
            "advanced_yaml is too deeply nested or too large", "advanced_yaml"
        ) from exc
    conflicts = set(environment) & set(managed_env_keys or ())
    if conflicts:
        raise EnvConflictError(list(conflicts))
    return value.strip()


def advanced_env_keys(value: str | None) -> set[str]:
    if value is None or not value.strip():
        return set()
    try:
        document = _load_advanced_yaml(value)
        if document is None:
            return set()
        if not isinstance(document, dict):
            raise ComposeError(
                "advanced_yaml must be a mapping of compose service fields", "advanced_yaml"
            )
        _validate_mapping_keys(document)
        return set(_advanced_environment(document))
    except (RecursionError, MemoryError) as exc:
        raise ComposeError(
            "advanced_yaml is too deeply nested or too large", "advanced_yaml"
        ) from exc


def project_name(slug: str) -> str:
    return f"vindegis-{slug}"


def deploy_dir(slug: str, settings: Settings | None = None) -> Path:
    root = Path((settings or get_settings()).service_root).resolve()
    path = (root / slug).resolve()
    if path.parent != root:
        raise ComposeError("service deploy path escapes SERVICE_ROOT", "slug")
    return path


def _deep_merge(base: dict, extra: dict) -> dict:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _escape_dollars(value):
    """Escape Compose interpolation in admin-supplied values."""
    if isinstance(value, str):
        return value.replace("$", "$$")
    if isinstance(value, list):
        return [_escape_dollars(item) for item in value]
    if isinstance(value, dict):
        return {key: _escape_dollars(item) for key, item in value.items()}
    return value


def _union_expose(ports: list[int], advanced_expose) -> list[str]:
    """Keep panel-generated endpoint ports even when advanced_yaml sets expose."""
    if isinstance(advanced_expose, list):
        extra = [str(item) for item in advanced_expose]
    elif isinstance(advanced_expose, dict):
        extra = [str(key) for key in advanced_expose]
    else:
        extra = []
    result: list[str] = []
    seen: set[str] = set()
    for item in [str(port) for port in ports] + extra:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def render_compose(service: Service, settings: Settings | None = None) -> dict:
    if not (service.image or "").strip():
        raise ComposeError("image is required for a managed service", "image")
    settings = settings or get_settings()
    network = settings.service_network
    ports = sorted({endpoint.internal_port for endpoint in service_endpoints(service)})
    definition: dict = {
        "image": _escape_dollars(service.image),
        "container_name": f"vindegis-{service.slug}",
        "restart": service.restart_policy,
        "networks": [network],
        "env_file": [".env"],
        "expose": [str(port) for port in ports],
    }
    volumes = _json_list(service.volumes)
    if volumes:
        definition["volumes"] = _escape_dollars(volumes)
    if service.command:
        definition["command"] = _escape_dollars(service.command)
    if service.healthcheck:
        definition["healthcheck"] = {"test": ["CMD-SHELL", _escape_dollars(service.healthcheck)]}
    if service.advanced_yaml:
        validated = validate_advanced_yaml(service.advanced_yaml)
        if validated:
            advanced = _load_advanced_yaml(validated) or {}
            if not isinstance(advanced, dict):
                raise ComposeError("advanced_yaml must be a mapping", "advanced_yaml")
            advanced = _escape_dollars(advanced)
            definition = _deep_merge(definition, advanced)
            if "expose" in advanced:
                definition["expose"] = _union_expose(ports, advanced["expose"])
    return {
        "name": project_name(service.slug),
        "services": {service.slug: definition},
        "networks": {network: {"external": True}},
    }


def render_compose_yaml(service: Service, settings: Settings | None = None) -> str:
    return yaml.safe_dump(render_compose(service, settings), sort_keys=False)


def _json_list(raw: str) -> list:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def _dotenv_value(value: str) -> str:
    if DOTENV_SAFE.match(value):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
    return f'"{escaped}"'


def env_values(envs: list[EnvVar]) -> dict[str, str]:
    return {env.key: secrets.decrypt(env.value_encrypted) for env in envs}


def render_env_values(values: dict[str, str]) -> str:
    lines = [f"{key}={_dotenv_value(values[key])}" for key in sorted(values)]
    return "\n".join(lines) + ("\n" if lines else "")


def render_env(envs: list[EnvVar]) -> str:
    return render_env_values(env_values(envs))


def collect_env_values(values: dict[str, str]) -> list[str]:
    return sorted(set(values.values()), key=len, reverse=True)


def write_files(
    service: Service,
    envs: list[EnvVar] | None = None,
    settings: Settings | None = None,
    values: dict[str, str] | None = None,
) -> tuple[Path, Path]:
    settings = settings or get_settings()
    directory = deploy_dir(service.slug, settings)
    directory.mkdir(parents=True, exist_ok=True)
    compose_path = directory / "compose.yaml"
    env_path = directory / ".env"
    if values is None:
        values = env_values(envs or [])
    _write_atomic(compose_path, render_compose_yaml(service, settings), 0o644)
    _write_atomic(env_path, render_env_values(values), 0o600)
    return compose_path, env_path


def snapshot_files(service: Service, settings: Settings | None = None) -> dict[Path, str | None]:
    directory = deploy_dir(service.slug, settings or get_settings())
    snapshot: dict[Path, str | None] = {}
    for path in (directory / "compose.yaml", directory / ".env"):
        try:
            snapshot[path] = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            snapshot[path] = None
    return snapshot


def restore_files(snapshot: dict[Path, str | None]) -> None:
    for path, content in snapshot.items():
        if content is None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        _write_atomic(path, content, 0o600 if path.name == ".env" else 0o644)


def _write_atomic(path: Path, content: str, mode: int) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
