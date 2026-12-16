import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.models.api import DeployActionOut, ServiceLogsOut, ServiceStatusOut
from app.models.db import Service
from app.services import audit as audit_service
from app.services import catalog
from app.services.auth import Identity
from app.services.deployer import DeployError, Deployer, get_deployer

log = logging.getLogger("webapp.deploy.api")

router = APIRouter(tags=["deploy"])


def _service(session: Session, service_id: int) -> Service:
    service = session.exec(
        select(Service)
        .where(Service.id == service_id)
        .options(selectinload(Service.endpoints))
    ).first()
    if service is None:
        raise api_error(404, "service_not_found")
    return service


def _audit(
    session: Session,
    identity: Identity,
    action: str,
    service: Service,
    *,
    result: str = "ok",
    summary: dict | None = None,
    error: str | None = None,
) -> None:
    audit_service.record(
        session,
        actor_sub=identity.sub,
        actor_email=identity.email,
        action=action,
        target_type="service",
        target_id=str(service.id),
        summary={"slug": service.slug, **(summary or {})},
        result=result,
        error=error,
    )


def _deploy_error(session: Session, identity: Identity, service: Service, action: str, exc: DeployError):
    try:
        _audit(
            session,
            identity,
            action,
            service,
            result="error",
            summary={"output": exc.output},
            error=exc.message,
        )
    except Exception:
        log.exception("could not write the failed deploy audit entry")
    return api_error(exc.status_code, exc.code, exc.message, output=exc.output)


@router.post("/services/{service_id}/deploy", response_model=DeployActionOut)
def deploy_service(
    service_id: int,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("operator")),
) -> DeployActionOut:
    service = _service(session, service_id)
    envs = catalog.env_list(session, service.id or 0)
    try:
        result = deployer.deploy(service, envs)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.deploy", exc) from exc
    _audit(session, identity, "service.deploy", service, summary={"state": result.state})
    return DeployActionOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        action="deploy",
        state=result.state,
        containers=result.containers,
        output=result.output,
    )


@router.post("/services/{service_id}/start", response_model=DeployActionOut)
def start_service(
    service_id: int,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("operator")),
) -> DeployActionOut:
    service = _service(session, service_id)
    try:
        result = deployer.start(service)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.start", exc) from exc
    _audit(session, identity, "service.start", service, summary={"state": result.state})
    return DeployActionOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        action="start",
        state=result.state,
        containers=result.containers,
        output=result.output,
    )


@router.post("/services/{service_id}/stop", response_model=DeployActionOut)
def stop_service(
    service_id: int,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("operator")),
) -> DeployActionOut:
    service = _service(session, service_id)
    try:
        result = deployer.stop(service)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.stop", exc) from exc
    _audit(session, identity, "service.stop", service, summary={"state": result.state})
    return DeployActionOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        action="stop",
        state=result.state,
        containers=result.containers,
        output=result.output,
    )


@router.post("/services/{service_id}/restart", response_model=DeployActionOut)
def restart_service(
    service_id: int,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("operator")),
) -> DeployActionOut:
    service = _service(session, service_id)
    try:
        result = deployer.restart(service)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.restart", exc) from exc
    _audit(session, identity, "service.restart", service, summary={"state": result.state})
    return DeployActionOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        action="restart",
        state=result.state,
        containers=result.containers,
        output=result.output,
    )


@router.get("/services/{service_id}/status", response_model=ServiceStatusOut)
def service_status(
    service_id: int,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("viewer")),
) -> ServiceStatusOut:
    service = _service(session, service_id)
    try:
        result = deployer.status(service)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.status", exc) from exc
    compose_path, _ = deployer.paths(service)
    return ServiceStatusOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        compose_file=str(compose_path),
        deployed=result.deployed,
        state=result.state,
        containers=result.containers,
        detail=result.detail,
    )


@router.get("/services/{service_id}/logs", response_model=ServiceLogsOut)
def service_logs(
    service_id: int,
    tail: int = Query(default=200, ge=1, le=1000),
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    identity: Identity = Depends(require_panel_role("operator")),
) -> ServiceLogsOut:
    service = _service(session, service_id)
    envs = catalog.env_list(session, service.id or 0)
    try:
        output = deployer.logs(service, envs, tail=tail)
    except DeployError as exc:
        raise _deploy_error(session, identity, service, "service.logs", exc) from exc
    return ServiceLogsOut(
        service_id=service.id or 0,
        project=f"vindegis-{service.slug}",
        output=output,
    )
