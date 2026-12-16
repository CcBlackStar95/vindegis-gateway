"""Environment overrides for services backed by the development Compose stack.

The panel owns containers only for managed services (non-empty image). An
unmanaged service normally has no container. When its slug names a service in a
configured stack Compose file, the panel may still push its environment into
that service: it writes a panel-owned override file and recreates only that
Compose service, leaving the stack file untouched.

Host bind mounts and build-based services are refused. They depend on paths
relative to the stack project and cannot be recreated safely from the panel
container.
"""

from __future__ import annotations

import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.config import Settings, get_settings
from app.models.db import EnvVar, Service
from app.services import compose
from app.services.deployer import ComposeRunner, scrub


class StackError(Exception):
    def __init__(
        self,
        message: str,
        code: str = "stack_error",
        status_code: int = 502,
        output: str = "",
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.output = output


@dataclass
class StackResult:
    target: str
    output: str
    state: str = "applied"


class StackManager:
    def __init__(self, settings: Settings | None = None, runner: ComposeRunner | None = None):
        self.settings = settings or get_settings()
        self.runner = runner or ComposeRunner(
            self.settings.docker_binary, self.settings.compose_timeout_seconds
        )
        self._lock = threading.Lock()
        self._names_cache: tuple[int | None, set[str]] = (None, set())

    def _base_path(self) -> Path | None:
        raw = self.settings.stack_compose_file.strip()
        if not raw:
            return None
        return Path(raw).expanduser()

    def _project_dir(self, base: Path) -> Path:
        raw = self.settings.stack_project_dir.strip()
        return Path(raw).expanduser() if raw else base.parent

    def configured(self) -> bool:
        return self._base_path() is not None

    def service_names(self) -> set[str]:
        base = self._base_path()
        if base is None:
            return set()
        try:
            mtime = base.stat().st_mtime_ns
        except OSError:
            return set()
        if self._names_cache[0] == mtime:
            return set(self._names_cache[1])
        try:
            document = self._read_document(base)
        except StackError:
            return set()
        services = document.get("services")
        names = (
            {name for name, definition in services.items() if self._eligible(definition)}
            if isinstance(services, dict)
            else set()
        )
        self._names_cache = (mtime, names)
        return set(names)

    def is_stack_service(self, slug: str) -> bool:
        return slug in self.service_names()

    def _eligible(self, definition) -> bool:
        if not isinstance(definition, dict):
            return False
        if definition.get("build"):
            return False
        image = definition.get("image")
        if not isinstance(image, str) or not image.strip():
            return False
        try:
            self._check_volumes(definition.get("volumes"))
        except StackError:
            return False
        return True

    def apply_env(self, service: Service, envs: list[EnvVar]) -> StackResult:
        if (service.image or "").strip():
            raise StackError(
                "managed services apply their environment through Apply container",
                code="managed_service",
                status_code=409,
            )
        base = self._base_path()
        if base is None:
            raise StackError(
                "stack compose file is not configured",
                code="stack_not_configured",
                status_code=409,
            )
        base = base.resolve()
        project_dir = self._project_dir(base).resolve()
        if not project_dir.is_dir():
            raise StackError(
                "stack project directory is not available",
                code="stack_not_available",
                status_code=409,
            )

        document = self._read_document(base)
        target = service.slug
        self._target(document, target)

        values_map = compose.env_values(envs)
        values = compose.collect_env_values(values_map)
        override = self._write_override(target, values_map)
        project = self._project_name(document, project_dir)
        args = [
            "-f",
            str(base),
            "-f",
            str(override),
            "--project-directory",
            str(project_dir),
            "--project-name",
            project,
            "up",
            "-d",
            "--no-deps",
            "--no-build",
            target,
        ]

        with self._lock:
            result = self.runner.run(args, cwd=project_dir)

        output = scrub(result.output or "", values)
        if result.returncode != 0:
            raise StackError(
                "stack compose apply failed",
                code="stack_apply_failed",
                status_code=502,
                output=output,
            )
        return StackResult(target=target, output=output)

    def remove_override(self, target: str) -> bool:
        path = Path(self.settings.service_root) / ".stack" / f"{target}.env.yaml"
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True

    def _read_document(self, base: Path) -> dict:
        try:
            document = yaml.safe_load(base.read_text(encoding="utf-8"))
        except OSError as exc:
            raise StackError(
                "stack compose file cannot be read",
                code="stack_not_available",
                status_code=409,
            ) from exc
        except yaml.YAMLError as exc:
            raise StackError(
                "stack compose file is not valid YAML",
                code="stack_invalid",
                status_code=502,
            ) from exc
        if not isinstance(document, dict):
            raise StackError(
                "stack compose file must be a mapping",
                code="stack_invalid",
                status_code=502,
            )
        return document

    def _target(self, document: dict, target: str) -> dict:
        services = document.get("services")
        definition = services.get(target) if isinstance(services, dict) else None
        if not isinstance(definition, dict):
            raise StackError(
                f"compose service '{target}' was not found in the stack file",
                code="stack_service_not_found",
                status_code=404,
            )
        if definition.get("build"):
            raise StackError(
                "services with a build section are not supported",
                code="stack_build_unsupported",
                status_code=409,
            )
        image = definition.get("image")
        if not isinstance(image, str) or not image.strip():
            raise StackError(
                "the compose service has no image",
                code="stack_image_missing",
                status_code=409,
            )
        self._check_volumes(definition.get("volumes"))
        return definition

    def _check_volumes(self, volumes) -> None:
        if volumes is None:
            return
        if not isinstance(volumes, list):
            raise StackError(
                "compose service volumes must be a list",
                code="stack_volumes_unsupported",
                status_code=409,
            )
        for entry in volumes:
            if isinstance(entry, str):
                source = entry.split(":", 1)[0]
            elif isinstance(entry, dict):
                if entry.get("type") == "bind":
                    source = str(entry.get("source") or "")
                else:
                    continue
            else:
                raise StackError(
                    "compose service volume entries are not supported",
                    code="stack_volumes_unsupported",
                    status_code=409,
                )
            if (
                source.startswith((".", "/", "~"))
                or "\\" in source
                or (len(source) > 1 and source[1] == ":")
            ):
                raise StackError(
                    "host bind mounts are not supported for stack-backed services",
                    code="stack_bind_unsupported",
                    status_code=409,
                )

    def _project_name(self, document: dict, project_dir: Path) -> str:
        configured = self.settings.stack_project.strip()
        if configured:
            return configured
        declared = document.get("name")
        if isinstance(declared, str) and declared.strip():
            return declared.strip()
        return project_dir.name

    def _write_override(self, target: str, values: dict[str, str]) -> Path:
        directory = Path(self.settings.service_root) / ".stack"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / f"{target}.env.yaml"
        document = {"services": {target: {"environment": values}}}
        content = yaml.safe_dump(document, allow_unicode=True, sort_keys=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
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
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return path


_stack_manager: StackManager | None = None
_stack_manager_lock = threading.Lock()


def get_stack_manager() -> StackManager:
    global _stack_manager
    if _stack_manager is None:
        with _stack_manager_lock:
            if _stack_manager is None:
                _stack_manager = StackManager()
    return _stack_manager


def reset_stack_manager() -> None:
    global _stack_manager
    with _stack_manager_lock:
        _stack_manager = None
