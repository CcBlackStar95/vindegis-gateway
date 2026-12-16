import logging

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.models.api import (
    KeycloakSyncOut,
    KeycloakUserActionsEmail,
    KeycloakUserCreate,
    KeycloakUserOut,
    KeycloakUserUpdate,
    ServiceRoleOut,
    UserRolesOut,
    UserRolesUpdate,
)
from app.services import audit as audit_service
from app.services.auth import Identity
from app.services.keycloak import (
    KeycloakError,
    KeycloakService,
    get_keycloak_admin,
)
from app.services.service_roles import (
    UnknownServiceRole,
    allowed_service_roles,
    available_services as discover_available_services,
    validate_service_roles,
)

log = logging.getLogger("webapp.users")

router = APIRouter(tags=["users"])


def _audit_action(
    session: Session,
    identity: Identity,
    *,
    action: str,
    target_type: str,
    target_id: str,
    summary: dict | None = None,
    result: str = "ok",
    error: str | None = None,
) -> None:
    audit_service.record(
        session,
        actor_sub=identity.sub,
        actor_email=identity.email,
        action=action,
        target_type=target_type,
        target_id=target_id,
        summary=summary,
        result=result,
        error=error,
    )


def _audit(
    session: Session,
    identity: Identity,
    *,
    user_id: str,
    summary: dict | None = None,
    result: str = "ok",
    error: str | None = None,
) -> None:
    _audit_action(
        session,
        identity,
        action="user.roles",
        target_type="user",
        target_id=user_id,
        summary=summary,
        result=result,
        error=error,
    )


def _audit_failure(
    session: Session,
    identity: Identity,
    *,
    user_id: str,
    summary: dict,
    error: str,
    action: str = "user.roles",
) -> None:
    try:
        _audit_action(
            session,
            identity,
            action=action,
            target_type="user",
            target_id=user_id,
            summary=summary,
            result="error",
            error=error,
        )
    except Exception:
        log.exception("could not write the failed user audit entry")


def _keycloak_error(exc: KeycloakError):
    return api_error(exc.status_code, exc.code, exc.message)


def _roles_out(
    available_services: list[ServiceRoleOut],
    *,
    user_id: str,
    service_roles: list[str],
    panel_roles: list[str],
) -> UserRolesOut:
    return UserRolesOut(
        user_id=user_id,
        service_roles=sorted(service_roles),
        panel_roles=sorted(panel_roles),
        available_services=available_services,
    )


@router.get("/users", response_model=list[KeycloakUserOut])
def list_users(
    search: str | None = Query(default=None, max_length=200),
    service: KeycloakService = Depends(get_keycloak_admin),
    _: object = Depends(require_panel_role("admin")),
) -> list[KeycloakUserOut]:
    try:
        users = service.list_users(search)
    except KeycloakError as exc:
        raise _keycloak_error(exc) from exc
    return [KeycloakUserOut(**user) for user in users]


@router.get("/users/{user_id}/roles", response_model=UserRolesOut)
def get_user_roles(
    user_id: str,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    _: object = Depends(require_panel_role("admin")),
) -> UserRolesOut:
    try:
        current = service.get_user_roles(user_id)
    except KeycloakError as exc:
        raise _keycloak_error(exc) from exc

    return _roles_out(
        discover_available_services(session),
        user_id=user_id,
        service_roles=current.get("service_roles", []),
        panel_roles=current.get("panel_roles", []),
    )


@router.put("/users/{user_id}/roles", response_model=UserRolesOut)
def replace_user_roles(
    user_id: str,
    payload: UserRolesUpdate,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> UserRolesOut:
    available_services = discover_available_services(session)
    try:
        desired = validate_service_roles(payload.roles, available_services)
    except UnknownServiceRole as exc:
        _audit_failure(
            session,
            identity,
            user_id=user_id,
            summary={"roles": payload.roles, "added": [], "removed": []},
            error="unknown_service_role",
        )
        raise api_error(
            422,
            "unknown_service_role",
            roles=exc.roles,
            available_services=[service.read_role for service in exc.available]
            + [service.write_role for service in exc.available],
        ) from exc

    try:
        result = service.set_service_roles(
            user_id,
            desired,
            allowed_roles=allowed_service_roles(available_services),
        )
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            user_id=user_id,
            summary={"roles": desired, "added": [], "removed": []},
            error=exc.code,
        )
        raise _keycloak_error(exc) from exc

    _audit(
        session,
        identity,
        user_id=user_id,
        summary={
            "roles": result.get("service_roles", desired),
            "added": result.get("added", []),
            "removed": result.get("removed", []),
        },
    )

    return _roles_out(
        available_services,
        user_id=user_id,
        service_roles=result.get("service_roles", desired),
        panel_roles=result.get("panel_roles", []),
    )


@router.post("/users", response_model=KeycloakUserOut, status_code=201)
def create_user(
    payload: KeycloakUserCreate,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakUserOut:
    username = payload.username.strip()
    if not username or len(username) > 255:
        raise api_error(422, "invalid_username", "username must be 1..255 characters")

    available = discover_available_services(session)
    try:
        desired = validate_service_roles(payload.roles, available)
    except UnknownServiceRole as exc:
        _audit_failure(
            session,
            identity,
            user_id="",
            summary={"username": username, "roles": payload.roles},
            error="unknown_service_role",
            action="user.create",
        )
        raise api_error(
            422,
            "unknown_service_role",
            roles=exc.roles,
            available_services=[role.read_role for role in exc.available]
            + [role.write_role for role in exc.available],
        ) from exc

    created_id = ""
    try:
        user = service.create_user(
            username=username,
            email=(payload.email or "").strip() or None,
            first_name=(payload.first_name or "").strip() or None,
            last_name=(payload.last_name or "").strip() or None,
            enabled=payload.enabled,
            temporary_password=payload.temporary_password or None,
        )
        created_id = user["id"]
        if desired:
            service.set_service_roles(
                created_id,
                desired,
                allowed_roles=allowed_service_roles(available),
            )
    except KeycloakError as exc:
        if created_id:
            try:
                service.delete_user(created_id)
            except Exception:
                log.exception("could not roll back the created user")
        _audit_failure(
            session,
            identity,
            user_id=created_id,
            summary={"username": username, "roles": desired},
            error=exc.code,
            action="user.create",
        )
        raise _keycloak_error(exc) from exc

    _audit_action(
        session,
        identity,
        action="user.create",
        target_type="user",
        target_id=created_id,
        summary={"username": username, "roles": desired, "enabled": user["enabled"]},
    )
    return KeycloakUserOut(**user)


@router.patch("/users/{user_id}", response_model=KeycloakUserOut)
def update_user(
    user_id: str,
    payload: KeycloakUserUpdate,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakUserOut:
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        raise api_error(422, "invalid_user_update", "no user fields were provided")
    try:
        user = service.update_user(user_id, fields)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            user_id=user_id,
            summary={"fields": sorted(fields)},
            error=exc.code,
            action="user.update",
        )
        raise _keycloak_error(exc) from exc

    _audit_action(
        session,
        identity,
        action="user.update",
        target_type="user",
        target_id=user_id,
        summary={"fields": sorted(fields), "enabled": user["enabled"]},
    )
    return KeycloakUserOut(**user)


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> dict:
    try:
        result = service.delete_user(user_id)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            user_id=user_id,
            summary={},
            error=exc.code,
            action="user.delete",
        )
        raise _keycloak_error(exc) from exc

    _audit_action(
        session,
        identity,
        action="user.delete",
        target_type="user",
        target_id=user_id,
        summary={},
    )
    return result


@router.post("/users/{user_id}/send-actions-email")
def send_user_actions_email(
    user_id: str,
    payload: KeycloakUserActionsEmail,
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> dict:
    try:
        result = service.send_actions_email(user_id, payload.actions)
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            user_id=user_id,
            summary={"actions": payload.actions},
            error=exc.code,
            action="user.invite",
        )
        raise _keycloak_error(exc) from exc

    _audit_action(
        session,
        identity,
        action="user.invite",
        target_type="user",
        target_id=user_id,
        summary={"actions": payload.actions},
    )
    return result


@router.post("/users/sync", response_model=KeycloakSyncOut)
def sync_users(
    session: Session = Depends(get_session),
    service: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> KeycloakSyncOut:
    try:
        results = service.sync_users()
    except KeycloakError as exc:
        _audit_failure(
            session,
            identity,
            user_id="",
            summary={},
            error=exc.code,
            action="user.sync",
        )
        raise _keycloak_error(exc) from exc

    _audit_action(
        session,
        identity,
        action="user.sync",
        target_type="user",
        target_id="",
        summary={"components": results},
    )
    return KeycloakSyncOut(
        synced=results,
        message="No user federation components are configured"
        if not results
        else f"Synced {len(results)} user federation component(s)",
    )
