import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings, get_settings
from app.services.process import (
    MAX_OUTPUT,
    CommandResult,
    ProcessError,
    limit_output,
    run_process,
)

log = logging.getLogger("webapp.gateway")
HEALTH_CACHE_SECONDS = 5
MANIFEST_VERSION = 1

__all__ = [
    "CommandResult",
    "CommandRunner",
    "GatewayConflict",
    "GatewayError",
    "GatewayManager",
    "get_gateway_manager",
]


class GatewayError(Exception):
    def __init__(self, message: str, *, output: str = "", rolled_back: bool = False):
        super().__init__(message)
        self.message = message
        self.output = output
        self.rolled_back = rolled_back


class GatewayConflict(GatewayError):
    def __init__(
        self,
        message: str,
        *,
        conflicts: list[str] | None = None,
        output: str = "",
        rolled_back: bool = False,
    ):
        super().__init__(message, output=output, rolled_back=rolled_back)
        self.conflicts = list(conflicts or [])


class CommandRunner:
    def __init__(self, binary: str):
        self.binary = binary

    def run(self, args: list[str], timeout: int) -> CommandResult:
        try:
            return run_process(
                self.binary,
                args,
                timeout=timeout,
                max_output=MAX_OUTPUT,
            )
        except ProcessError as exc:
            raise GatewayError(exc.message) from exc


@dataclass
class TestResult:
    valid: bool
    output: str


@dataclass
class ApplyResult:
    applied: bool
    rolled_back: bool
    route_count: int
    health: str
    backup: str | None
    output: str
    preserved: list[str] = field(default_factory=list)
    preserved_count: int = 0


@dataclass
class _MergeResult:
    document: list[dict]
    preserved: list[str]
    managed: list[str]


class GatewayManager:
    def __init__(self, settings: Settings | None = None, runner: CommandRunner | None = None):
        self.settings = settings or get_settings()
        self.runner = runner or CommandRunner(self.settings.docker_binary)
        self._lock = threading.Lock()
        self._health_cache: tuple[float, str] | None = None

    @property
    def config_path(self) -> Path:
        return Path(self.settings.gateway_routes_path)

    @property
    def backup_path(self) -> Path:
        return Path(str(self.config_path) + ".bak")

    @property
    def manifest_path(self) -> Path:
        return Path(str(self.config_path) + ".managed")

    @property
    def manifest_backup_path(self) -> Path:
        return Path(str(self.manifest_path) + ".bak")

    def _write_atomic(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            mode = int(str(self.settings.gateway_routes_mode), 8)
            os.chmod(temporary, mode)
            os.replace(temporary, path)
            os.chmod(path, mode)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def serialize(self, document: list[dict]) -> str:
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"

    def serialize_manifest(self, names: list[str]) -> str:
        return (
            json.dumps(
                {"version": MANIFEST_VERSION, "names": names},
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )

    def _existing(self) -> str | None:
        try:
            return self.config_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _existing_manifest(self) -> str | None:
        try:
            return self.manifest_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _restore(self, existing: str | None) -> None:
        if existing is None:
            try:
                self.config_path.unlink(missing_ok=True)
            except OSError as exc:
                raise GatewayError("could not remove the failed route file") from exc
            return
        self._write_atomic(self.config_path, existing)

    def _restore_manifest(self, existing: str | None) -> None:
        if existing is None:
            try:
                self.manifest_path.unlink(missing_ok=True)
            except OSError as exc:
                raise GatewayError("could not remove the route ownership manifest") from exc
            return
        self._write_atomic(self.manifest_path, existing)

    def _prepare(self, document: list[dict], existing: str | None, manifest: str | None) -> _MergeResult:
        routes = _parse_routes(existing)
        managed = set(_parse_manifest(manifest))
        panel = _validate_panel_document(document)
        unmanaged = [entry for entry in routes if entry["name"] not in managed]
        unmanaged_names = {entry["name"] for entry in unmanaged}
        panel_names = [entry["name"] for entry in panel]
        conflicts = sorted(name for name in panel_names if name in unmanaged_names)
        if conflicts:
            raise GatewayConflict(
                "panel routes conflict with unmanaged routes: " + ", ".join(conflicts),
                conflicts=conflicts,
            )
        return _MergeResult(
            document=unmanaged + panel,
            preserved=[entry["name"] for entry in unmanaged],
            managed=panel_names,
        )

    def _docker(self, *args: str, timeout: int | None = None) -> CommandResult:
        return self.runner.run(
            ["exec", self.settings.gateway_container, *args],
            timeout=timeout or self.settings.gateway_timeout_seconds,
        )

    def _test(self) -> CommandResult:
        return self._docker("openresty", "-t")

    def _reload(self) -> CommandResult:
        return self._docker("openresty", "-s", "reload")

    def _health(self) -> CommandResult:
        timeout = self.settings.gateway_health_timeout_seconds
        return self._docker(
            "wget",
            "-q",
            "-T",
            str(timeout),
            "--tries=1",
            "-O",
            "-",
            "http://127.0.0.1:8080/healthz",
            timeout=timeout,
        )

    def validate(self, document: list[dict]) -> TestResult:
        with self._lock:
            existing = self._existing()
            manifest = self._existing_manifest()
            merged = self._prepare(document, existing, manifest)
            if existing is not None:
                self._write_atomic(self.backup_path, existing)
            try:
                self._write_atomic(self.config_path, self.serialize(merged.document))
                result = self._test()
            finally:
                self._restore(existing)
            return TestResult(valid=result.returncode == 0, output=result.output)

    def _rollback(self, existing: str | None, manifest: str | None, output: str) -> str:
        try:
            self._restore(existing)
            self._restore_manifest(manifest)
        except Exception as exc:
            return _merge(output, f"rollback failed: {exc}")
        try:
            return _merge(output, self._reload().output)
        except Exception as exc:
            return _merge(output, f"reload after rollback failed: {exc}")

    def apply(self, document: list[dict]) -> ApplyResult:
        with self._lock:
            existing = self._existing()
            manifest = self._existing_manifest()
            merged = self._prepare(document, existing, manifest)

            if existing is not None:
                self._write_atomic(self.backup_path, existing)
            else:
                try:
                    self.backup_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if manifest is not None:
                self._write_atomic(self.manifest_backup_path, manifest)
            else:
                try:
                    self.manifest_backup_path.unlink(missing_ok=True)
                except OSError:
                    pass

            try:
                self._write_atomic(self.config_path, self.serialize(merged.document))
            except Exception as exc:
                output = self._rollback(existing, manifest, str(exc))
                raise GatewayError(
                    "could not write the route configuration",
                    output=output,
                    rolled_back=True,
                ) from exc

            try:
                self._write_atomic(self.manifest_path, self.serialize_manifest(merged.managed))
            except Exception as exc:
                output = self._rollback(
                    existing,
                    manifest,
                    f"could not write the route ownership manifest: {exc}",
                )
                raise GatewayError(
                    "could not write the route ownership manifest",
                    output=output,
                    rolled_back=True,
                ) from exc

            tested = reloaded = health = None
            try:
                tested = self._test()
                if tested.returncode != 0:
                    raise GatewayError(
                        "gateway rejected the route configuration",
                        output=tested.output,
                    )
                reloaded = self._reload()
                if reloaded.returncode != 0:
                    raise GatewayError("gateway reload failed", output=reloaded.output)
                health = self._health()
                if health.returncode != 0 or health.output.strip() != "ok":
                    raise GatewayError(
                        "gateway did not pass its health check after reload",
                        output=health.output,
                    )
            except GatewayError as exc:
                output = self._rollback(existing, manifest, exc.output)
                raise GatewayError(exc.message, output=output, rolled_back=True) from exc
            except Exception as exc:
                output = self._rollback(existing, manifest, str(exc))
                raise GatewayError("gateway apply failed", output=output, rolled_back=True) from exc

            self._health_cache = (time.monotonic(), "ok")
            return ApplyResult(
                applied=True,
                rolled_back=False,
                route_count=len(document),
                health="ok",
                backup=str(self.backup_path) if existing is not None else None,
                output=_merge(tested.output, reloaded.output, health.output),
                preserved=merged.preserved,
                preserved_count=len(merged.preserved),
            )

    def health(self) -> str:
        now = time.monotonic()
        if self._health_cache and now - self._health_cache[0] < HEALTH_CACHE_SECONDS:
            return self._health_cache[1]
        result = self._health()
        state = "ok" if result.returncode == 0 and result.output.strip() == "ok" else "error"
        self._health_cache = (now, state)
        return state


def _parse_routes(raw: str | None) -> list[dict]:
    if raw is None or not raw.strip():
        return []
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GatewayConflict("the existing routes file is not valid JSON") from exc
    if not isinstance(document, list):
        raise GatewayConflict("the existing routes file must contain a JSON array")
    names: set[str] = set()
    for entry in document:
        if not isinstance(entry, dict):
            raise GatewayConflict("the existing routes file contains a non-object entry")
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            raise GatewayConflict("the existing routes file contains a route without a string name")
        if name in names:
            raise GatewayConflict(
                "the existing routes file contains duplicate route names: " + name
            )
        names.add(name)
    return document


def _parse_manifest(raw: str | None) -> list[str]:
    if raw is None:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GatewayConflict("the route ownership manifest is not valid JSON") from exc
    if not isinstance(data, dict):
        raise GatewayConflict("the route ownership manifest must be a JSON object")
    version = data.get("version")
    if isinstance(version, bool) or version != MANIFEST_VERSION:
        raise GatewayConflict(
            f"the route ownership manifest must use version {MANIFEST_VERSION}"
        )
    names = data.get("names")
    if not isinstance(names, list):
        raise GatewayConflict("the route ownership manifest must contain a list of names")
    result: list[str] = []
    seen: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name:
            raise GatewayConflict("the route ownership manifest contains an invalid name")
        if name in seen:
            raise GatewayConflict(
                "the route ownership manifest contains duplicate names: " + name
            )
        seen.add(name)
        result.append(name)
    return result


def _validate_panel_document(document: list[dict]) -> list[dict]:
    if not isinstance(document, list):
        raise GatewayConflict("the panel route document must be a JSON array")
    names: set[str] = set()
    for entry in document:
        if not isinstance(entry, dict):
            raise GatewayConflict("the panel route document contains a non-object entry")
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            raise GatewayConflict("the panel route document contains a route without a string name")
        if name in names:
            raise GatewayConflict(
                "the panel route document contains duplicate route names: " + name
            )
        names.add(name)
    return document


def _merge(*values: str) -> str:
    return limit_output("\n".join(value for value in values if value), MAX_OUTPUT)


_manager: GatewayManager | None = None
_manager_lock = threading.Lock()


def get_gateway_manager() -> GatewayManager:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                _manager = GatewayManager()
    return _manager


def reset_gateway_manager() -> None:
    global _manager
    with _manager_lock:
        _manager = None
