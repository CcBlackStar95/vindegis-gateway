import json
import logging
import os
import tempfile
from pathlib import Path

from sqlmodel import Session, select
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.db import get_engine
from app.models.db import Service
from app.services.endpoints import resolved_tunnel_name, service_endpoints

log = logging.getLogger("webapp.tunnel")

MAP_VERSION = 1


def render(session: Session) -> dict:
    """Build the tunnel service map from enabled, tunnel-enabled endpoints.

    Each entry is keyed by the endpoint's resolved ``tunnel_name``: the default
    endpoint uses the service slug, other endpoints use ``<slug>-<name>``. The
    ``host`` remains the service slug used for container DNS.
    """
    services = session.exec(
        select(Service)
        .where(Service.enabled.is_(True))
        .options(selectinload(Service.endpoints))
        .order_by(Service.slug)
    ).all()
    allow_host_targets = get_settings().tunnel_allow_host_targets
    entries: dict[str, dict] = {}
    for service in services:
        for endpoint in service_endpoints(service):
            tunnel_name = resolved_tunnel_name(service.slug, endpoint)
            if tunnel_name is None:
                continue
            host_override = getattr(endpoint, "tunnel_host", None)
            if host_override and (
                not allow_host_targets or str(service.image or "").strip()
            ):
                # never emit a host target that the current gate/image forbids;
                # an image-only PATCH or a disabled gate must not keep it alive
                host_override = None
            entries[tunnel_name] = {
                "host": host_override or service.slug,
                "port": endpoint.internal_port,
            }
    return {"version": MAP_VERSION, "services": entries}


def map_path() -> Path:
    return Path(get_settings().tunnel_map_path)


def write(document: dict, path: Path | None = None) -> Path:
    """Write the map atomically: same-directory temp file, fsync, replace."""
    target = Path(path or map_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f"{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, separators=(",", ":"), sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
        _fsync_directory(target.parent)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target


def _fsync_directory(directory: Path) -> None:
    """Best-effort directory fsync; not available on every platform."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def sync(session: Session) -> bool:
    """Rewrite the map from the current DB state.

    Failures are logged, never raised: the service change is already committed
    and must not fail because the map could not be refreshed.
    """
    target = map_path()
    try:
        document = render(session)
        write(document, target)
    except Exception:
        log.exception("could not write the tunnel service map at %s", target)
        return False
    log.info(
        "tunnel service map written at %s (%d services)",
        target,
        len(document["services"]),
    )
    return True


def sync_from_engine() -> bool:
    """Open a session and sync the map; used at startup after migrations."""
    with Session(get_engine()) as session:
        return sync(session)
