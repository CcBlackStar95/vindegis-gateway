import logging
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.models.api import GatewayApplyOut, GatewayStatusOut, GatewayValidateOut
from app.models.db import Service
from app.services import audit as audit_service
from app.services import routes as route_service
from app.services.auth import Identity
from app.services.gateway import (
    GatewayConflict,
    GatewayError,
    GatewayManager,
    get_gateway_manager,
)

log = logging.getLogger("webapp.gateway.api")

router = APIRouter(tags=["gateway"])


def _document(session: Session) -> list[dict]:
    services = session.exec(
        select(Service).options(selectinload(Service.endpoints))
    ).all()
    return route_service.render_document(list(services))


def _audit_failure(
    session: Session,
    identity: Identity,
    error: str,
    output: str,
    rolled_back: bool,
    conflicts: list[str] | None = None,
) -> None:
    summary: dict[str, object] = {
        "error": error,
        "rolled_back": rolled_back,
        "output": output,
    }
    if conflicts is not None:
        summary["conflicts"] = conflicts
    try:
        audit_service.record(
            session,
            actor_sub=identity.sub,
            actor_email=identity.email,
            action="gateway.apply",
            target_type="gateway",
            target_id="routes",
            summary=summary,
            result="error",
            error=error,
        )
    except Exception:
        log.exception("could not write the failed gateway audit entry")


@router.get("/gateway/status", response_model=GatewayStatusOut)
def gateway_status(
    session: Session = Depends(get_session),
    manager: GatewayManager = Depends(get_gateway_manager),
    _: object = Depends(require_panel_role("viewer")),
) -> GatewayStatusOut:
    route_count = len(_document(session))
    config = Path(manager.settings.gateway_routes_path)
    try:
        health = manager.health()
        detail = None
    except GatewayError as exc:
        health = "error"
        detail = exc.message

    last_rows, _ = audit_service.list_entries(session, action="gateway.apply", limit=1)
    last = last_rows[0] if last_rows else None
    return GatewayStatusOut(
        container=manager.settings.gateway_container,
        config_file=str(config),
        config_exists=config.exists(),
        route_count=int(route_count),
        health=health,
        detail=detail,
        last_apply_at=last.created_at if last else None,
        last_apply_result=last.result if last and last.result in ("ok", "error") else None,
    )


@router.post("/gateway/validate", response_model=GatewayValidateOut)
def gateway_validate(
    session: Session = Depends(get_session),
    manager: GatewayManager = Depends(get_gateway_manager),
    _: object = Depends(require_panel_role("admin")),
) -> GatewayValidateOut:
    document = _document(session)
    try:
        result = manager.validate(document)
    except GatewayConflict as exc:
        raise api_error(
            409,
            "route_ownership_conflict",
            exc.message,
            conflicts=exc.conflicts,
        ) from exc
    except GatewayError as exc:
        raise api_error(503, "gateway_unavailable", exc.message, output=exc.output) from exc
    return GatewayValidateOut(valid=result.valid, route_count=len(document), output=result.output)


@router.post("/gateway/apply", response_model=GatewayApplyOut)
def gateway_apply(
    session: Session = Depends(get_session),
    manager: GatewayManager = Depends(get_gateway_manager),
    identity: Identity = Depends(require_panel_role("admin")),
) -> GatewayApplyOut:
    document = _document(session)
    try:
        result = manager.apply(document)
    except GatewayConflict as exc:
        _audit_failure(
            session,
            identity,
            exc.message,
            exc.output,
            exc.rolled_back,
            conflicts=exc.conflicts,
        )
        raise api_error(
            409,
            "route_ownership_conflict",
            exc.message,
            conflicts=exc.conflicts,
        ) from exc
    except GatewayError as exc:
        _audit_failure(session, identity, exc.message, exc.output, exc.rolled_back)
        raise api_error(
            502,
            "gateway_apply_failed",
            exc.message,
            output=exc.output,
            rolled_back=exc.rolled_back,
        ) from exc

    audit_service.record(
        session,
        actor_sub=identity.sub,
        actor_email=identity.email,
        action="gateway.apply",
        target_type="gateway",
        target_id="routes",
        summary={
            "route_count": result.route_count,
            "preserved_count": result.preserved_count,
            "preserved_routes": result.preserved,
            "backup": result.backup,
            "rolled_back": result.rolled_back,
        },
        result="ok",
    )
    return GatewayApplyOut(
        applied=result.applied,
        rolled_back=result.rolled_back,
        route_count=result.route_count,
        health=result.health,
        backup=result.backup,
        output=result.output,
        preserved_count=result.preserved_count,
        preserved_routes=result.preserved,
    )
