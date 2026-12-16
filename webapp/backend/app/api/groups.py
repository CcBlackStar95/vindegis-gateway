import logging
import re

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.models.api import (
    KeycloakGroupCreate,
    KeycloakGroupDetailOut,
    KeycloakGroupMemberAdd,
    KeycloakGroupOut,
    KeycloakGroupRolesUpdate,
)
from app.services import audit as audit_service
from app.services.auth import Identity
from app.services.keycloak import KeycloakError, KeycloakService, get_keycloak_admin
from app.services.service_roles import (
    UnknownServiceRole,
    allowed_service_roles,
    available_services,
    validate_service_roles,
)

log = logging.getLogger("webapp.groups")

router = APIRouter(tags=["groups"])

GROUP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$")


def _keycloak_error(exc: KeycloakError):
    return api_error(exc.status_code, exc.code, exc.message)


def _audit(
    session: Session,
    identity: Identity,
    *,
    action: str,
    group_id: str,
    summary: dict | None = None,
    result: str = "ok",
    error: str | None = None,
) -> None:
    audit_service.record(
        session,
        actor_sub=identity.sub,
        actor_email=identity.email,
        action=action,
        target_type="group",
        target_id=group_id,
        summary=summary,
        result=result,
        error=error,
    )


def _audit_failure(
    session: Session,
    identity: Identity,
    *,
    action: str,
    group_id: str,
    summary: dict | None = None,
    error: str,
) -> None:
    try:
        _audit(
            session,
            identity,
            action=action,
            group_id=group_id,
            summary=summary,
            result="error",
            error=error,
        )
    except Exception:
        log.exception("could not write the failed group audit entry")


def _detail(detail: dict, available) -> KeycloakGroupDetailOut:
    return KeycloakGroupDetailOut(available_services=available, **detail)


def _unknown_role_error(
    session: Session,
    identity: Identity,
    *,
    action: str,
    group_id: str,
    requested: list[str],
    exc: UnknownServiceRole,
):
    _audit_failure(
        session,
        identity,
        action=action,
        group_id=group_id,
        summary={"roles": requested},
        error="unknown_service_role",
    )
    return api_error(
        422,
        "unknown_service_role",
        roles=exc.roles,
        available_services=[role.read_role for role in exc.available]
        + [role.write_role for role in exc.available],
    )


@router.get("/groups", response_model=list[KeycloakGroupOut])
def list_groups(
    search: str | None = Query(default=None, max_length=200),
    service: KeycloakService = Depends(get_keycloak_admin),
    _: object = Depends(require_panel_role("admin")),
) -> list[KeycloakGroupOut]:
    try:
        groups = service.list_groups(search)
    except KeycloakError as exc:
        raise _keycloak_error(exc) from exc
    return [KeycloakGroupOut(**group) for group in groups]


@router.post("/groups", response_model=KeycloakGroupDetailOut, status_code=201)
def create_group(
    payload: KeycloakGroupCreate,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakGroupDetailOut:
    name = payload.name.strip()
    if not GROUP_NAME_RE.match(name):
        raise api_error(
            422,
            "invalid_group_name",
            "group names use letters, numbers, dot, dash, underscore or space",
        )
    available = available_services(session)
    try:
        desired = validate_service_roles(payload.roles, available)
    except UnknownServiceRole as exc:
        raise _unknown_role_error(
            session,
            identity,
            action="group.create",
            group_id="",
            requested=payload.roles,
            exc=exc,
        ) from exc

    try:
        group = service.create_group(
            name,
            desired,
            allowed_roles=allowed_service_roles(available),
        )
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            action="group.create",
            group_id="",
            summary={"name": name, "roles": desired},
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(
        session,
        identity,
        action="group.create",
        group_id=group["id"],
        summary={"name": name, "roles": desired},
    )
    return _detail(group, available)


@router.get("/groups/{group_id}", response_model=KeycloakGroupDetailOut)
def get_group(
    group_id: str,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    _: object = Depends(require_panel_role("admin")),
) -> KeycloakGroupDetailOut:
    try:
        group = service.get_group(group_id)
    except KeycloakError as exc:
        raise _keycloak_error(exc) from exc
    return _detail(group, available_services(session))


@router.delete("/groups/{group_id}")
def delete_group(
    group_id: str,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> dict:
    try:
        result = service.delete_group(group_id)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            action="group.delete",
            group_id=group_id,
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(session, identity, action="group.delete", group_id=group_id)
    return result


@router.put("/groups/{group_id}/roles", response_model=KeycloakGroupDetailOut)
def replace_group_roles(
    group_id: str,
    payload: KeycloakGroupRolesUpdate,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakGroupDetailOut:
    available = available_services(session)
    try:
        desired = validate_service_roles(payload.roles, available)
    except UnknownServiceRole as exc:
        raise _unknown_role_error(
            session,
            identity,
            action="group.roles",
            group_id=group_id,
            requested=payload.roles,
            exc=exc,
        ) from exc

    try:
        group = service.set_group_roles(
            group_id,
            desired,
            allowed_roles=allowed_service_roles(available),
        )
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            action="group.roles",
            group_id=group_id,
            summary={"roles": desired},
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(
        session,
        identity,
        action="group.roles",
        group_id=group_id,
        summary={"roles": desired},
    )
    return _detail(group, available)


@router.post("/groups/{group_id}/members", response_model=KeycloakGroupDetailOut)
def add_group_member(
    group_id: str,
    payload: KeycloakGroupMemberAdd,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakGroupDetailOut:
    user_id = payload.user_id.strip()
    if not user_id:
        raise api_error(422, "invalid_user_id", "user_id is required")
    try:
        group = service.add_group_member(group_id, user_id)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            action="group.members",
            group_id=group_id,
            summary={"user_id": user_id, "change": "add"},
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(
        session,
        identity,
        action="group.members",
        group_id=group_id,
        summary={"user_id": user_id, "change": "add"},
    )
    return _detail(group, available_services(session))


@router.delete(
    "/groups/{group_id}/members/{user_id}",
    response_model=KeycloakGroupDetailOut,
)
def remove_group_member(
    group_id: str,
    user_id: str,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakGroupDetailOut:
    try:
        group = service.remove_group_member(group_id, user_id)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            action="group.members",
            group_id=group_id,
            summary={"user_id": user_id, "change": "remove"},
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(
        session,
        identity,
        action="group.members",
        group_id=group_id,
        summary={"user_id": user_id, "change": "remove"},
    )
    return _detail(group, available_services(session))
