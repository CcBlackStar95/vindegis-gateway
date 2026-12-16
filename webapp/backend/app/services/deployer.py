import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings, get_settings
from app.models.db import EnvVar, Service
from app.services import compose
from app.services.process import (
    MAX_OUTPUT,
    CommandResult,
    ProcessError,
    limit_output,
    run_process,
)

log = logging.getLogger("webapp.deployer")

STATUS_CACHE_SECONDS = 2


@dataclass
class DeployError(Exception):
    message: str
    code: str = "deploy_failed"
    output: str = ""
    status_code: int = 502


def _require_managed(service: Service) -> None:
    if not (service.image or "").strip():
        raise DeployError(
            "service has no image; it is unmanaged",
            code="not_managed",
            status_code=409,
        )


@dataclass
class DeployResult:
    action: str
    state: str
    containers: list[dict] = field(default_factory=list)
    output: str = ""


@dataclass
class StatusResult:
    deployed: bool
    state: str
    containers: list[dict] = field(default_factory=list)
    detail: str = ""


class ComposeRunner:
    def __init__(self, binary: str, timeout: int):
        self.binary = binary
        self.timeout = timeout

    def run(self, args: list[str], cwd: Path, timeout: int | None = None) -> CommandResult:
        env = {key: value for key, value in os.environ.items() if not key.startswith("WEBAPP_")}
        try:
            return run_process(
                self.binary,
                ["compose", *args],
                timeout=timeout or self.timeout,
                cwd=cwd,
                env=env,
                max_output=MAX_OUTPUT,
            )
        except ProcessError as exc:
            raise DeployError(exc.message) from exc


def _ps_containers(output: str) -> list[dict]:
    text = (output or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]

    rows = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


def _container_running(container: dict) -> bool:
    state = str(container.get("State") or container.get("state") or "").lower()
    status = str(container.get("Status") or container.get("status") or "").lower()
    return state == "running" or status.startswith("up")


def _state(containers: list[dict], deployed: bool) -> str:
    if not containers:
        return "stopped" if deployed else "unknown"
    running = sum(1 for container in containers if _container_running(container))
    if running == len(containers):
        return "running"
    if running:
        return "partial"
    return "stopped"


def scrub(text: str, values: list[str]) -> str:
    for value in values:
        if value and len(value) >= 4:
            text = text.replace(value, "***")
    return limit_output(text)


class Deployer:
    def __init__(self, settings: Settings | None = None, runner: ComposeRunner | None = None):
        self.settings = settings or get_settings()
        self.runner = runner or ComposeRunner(
            self.settings.docker_binary, self.settings.compose_timeout_seconds
        )
        self._locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()
        self._status_cache: dict[str, tuple[float, StatusResult]] = {}

    def _lock(self, slug: str) -> threading.Lock:
        with self._locks_lock:
            return self._locks.setdefault(slug, threading.Lock())

    def paths(self, service: Service) -> tuple[Path, Path]:
        directory = compose.deploy_dir(service.slug, self.settings)
        return directory / "compose.yaml", directory / ".env"

    def _run(self, service: Service, args: list[str], timeout: int | None = None) -> CommandResult:
        compose_path, _ = self.paths(service)
        directory = compose_path.parent
        resolved_timeout = timeout or self.settings.compose_timeout_seconds
        return self.runner.run(
            [
                "-f",
                str(compose_path),
                "--project-name",
                compose.project_name(service.slug),
                *args,
            ],
            directory,
            timeout=resolved_timeout,
        )

    def _cache(self, service: Service, status: StatusResult) -> None:
        self._status_cache[service.slug] = (time.monotonic(), status)

    def deploy(self, service: Service, envs: list[EnvVar]) -> DeployResult:
        _require_managed(service)
        with self._lock(service.slug):
            values_map = compose.env_values(envs)
            values = compose.collect_env_values(values_map)
            snapshot = compose.snapshot_files(service, self.settings)
            try:
                compose.write_files(service, settings=self.settings, values=values_map)

                tested = self._run(service, ["config", "-q"])
                if tested.returncode != 0:
                    raise DeployError(
                        "compose validation failed",
                        code="compose_invalid",
                        output=scrub(tested.output, values),
                    )
                self._run(service, ["stop", service.slug])
                self._run(service, ["rm", "-f", service.slug])
                up = self._run(service, ["up", "-d"])
                if up.returncode != 0:
                    raise DeployError(
                        "compose up failed",
                        code="compose_up_failed",
                        output=scrub(up.output, values),
                    )
            except compose.ComposeError as exc:
                compose.restore_files(snapshot)
                raise DeployError(exc.message, code="invalid_compose", status_code=422) from exc
            except DeployError:
                compose.restore_files(snapshot)
                raise
            except Exception as exc:
                compose.restore_files(snapshot)
                raise DeployError("deploy failed", output=scrub(str(exc), values)) from exc

            status = self._status_locked(service, values)
            self._cache(service, status)
            return DeployResult(
                action="deploy",
                state=status.state,
                containers=status.containers,
                output=scrub(up.output, values),
            )

    def _require_files(self, service: Service) -> None:
        compose_path, _ = self.paths(service)
        if not compose_path.exists():
            raise DeployError(
                "compose files are missing; deploy the service first",
                code="not_deployed",
                status_code=409,
            )

    def start(self, service: Service) -> DeployResult:
        _require_managed(service)
        with self._lock(service.slug):
            self._require_files(service)
            result = self._run(service, ["up", "-d"])
            if result.returncode != 0:
                raise DeployError("compose up failed", output=limit_output(result.output))
            status = self._status_locked(service, [])
            self._cache(service, status)
            return DeployResult(action="start", state=status.state, containers=status.containers)

    def stop(self, service: Service) -> DeployResult:
        _require_managed(service)
        with self._lock(service.slug):
            self._require_files(service)
            result = self._run(service, ["stop"])
            if result.returncode != 0:
                raise DeployError("compose stop failed", output=limit_output(result.output))
            stopped = StatusResult(deployed=True, state="stopped")
            self._cache(service, stopped)
            return DeployResult(action="stop", state="stopped", containers=[])

    def destroy(self, service: Service) -> DeployResult:
        _require_managed(service)
        with self._lock(service.slug):
            self._require_files(service)
            result = self._run(service, ["down"])
            if result.returncode != 0:
                raise DeployError("compose down failed", output=limit_output(result.output))
            self._cache(service, StatusResult(deployed=False, state="stopped"))
            return DeployResult(action="destroy", state="stopped", containers=[])

    def restart(self, service: Service) -> DeployResult:
        _require_managed(service)
        with self._lock(service.slug):
            self._require_files(service)
            result = self._run(service, ["restart"])
            if result.returncode != 0:
                raise DeployError("compose restart failed", output=limit_output(result.output))
            status = self._status_locked(service, [])
            self._cache(service, status)
            return DeployResult(action="restart", state=status.state, containers=status.containers)

    def status(self, service: Service) -> StatusResult:
        _require_managed(service)
        with self._lock(service.slug):
            cached = self._status_cache.get(service.slug)
            if cached and time.monotonic() - cached[0] < STATUS_CACHE_SECONDS:
                return cached[1]
            status = self._status_locked(service, [])
            self._cache(service, status)
            return status

    def _status_locked(self, service: Service, values: list[str]) -> StatusResult:
        compose_path, _ = self.paths(service)
        deployed = compose_path.exists()
        if not deployed:
            return StatusResult(deployed=False, state="unknown")
        result = self._run(service, ["ps", "--format", "json"])
        if result.returncode != 0:
            return StatusResult(
                deployed=True,
                state="unknown",
                detail=scrub(result.output, values),
            )
        containers = _ps_containers(result.output)
        return StatusResult(
            deployed=True,
            state=_state(containers, deployed),
            containers=containers,
        )

    def logs(self, service: Service, envs: list[EnvVar], tail: int = 200) -> str:
        _require_managed(service)
        with self._lock(service.slug):
            compose_path, _ = self.paths(service)
            if not compose_path.exists():
                return ""
            result = self._run(service, ["logs", "--no-color", "--tail", str(tail)])
            values = compose.collect_env_values(compose.env_values(envs))
            return scrub(result.output, values)


_deployer: Deployer | None = None
_deployer_lock = threading.Lock()


def get_deployer() -> Deployer:
    global _deployer
    if _deployer is None:
        with _deployer_lock:
            if _deployer is None:
                _deployer = Deployer()
    return _deployer


def reset_deployer() -> None:
    global _deployer
    with _deployer_lock:
        _deployer = None
