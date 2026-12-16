import logging
from collections.abc import Callable

from fastapi import Depends, Request
from sqlmodel import Session

from app.config import get_settings
from app.db import get_session
from app.errors import api_error
from app.services import audit as audit_service
from app.services.auth import Identity, get_current_identity

log = logging.getLogger("webapp.deps")

PANEL_SETTING = {"viewer": "viewer_role", "operator": "operator_role", "admin": "admin_role"}


def _record_denial(
    session: Session,
    identity: Identity,
    request: Request,
    required: tuple[str, ...],
) -> None:
    try:
        audit_service.record(
            session,
            actor_sub=identity.sub,
            actor_email=identity.email,
            action="authz.denied",
            target_type="endpoint",
            target_id=f"{request.method} {request.url.path}",
            summary={"required_roles": list(required), "held_roles": identity.role_list},
            result="error",
            error="forbidden",
        )
    except Exception:
        log.exception("could not write the authorization audit entry")


def _authorize(
    identity: Identity,
    session: Session,
    request: Request,
    required: tuple[str, ...],
) -> Identity:
    if identity.has_any(required):
        return identity
    _record_denial(session, identity, request, required)
    raise api_error(403, "forbidden", required_roles=list(required))


def require_roles(*required: str) -> Callable[..., Identity]:
    """Dependency factory enforcing explicit role names."""

    def dependency(
        request: Request,
        identity: Identity = Depends(get_current_identity),
        session: Session = Depends(get_session),
    ) -> Identity:
        return _authorize(identity, session, request, required)

    return dependency


def require_panel_role(level: str) -> Callable[..., Identity]:
    """Dependency factory resolving a panel role name at request time."""

    try:
        setting_name = PANEL_SETTING[level]
    except KeyError as exc:
        raise ValueError(f"unknown panel role level: {level}") from exc

    def dependency(
        request: Request,
        identity: Identity = Depends(get_current_identity),
        session: Session = Depends(get_session),
    ) -> Identity:
        role = getattr(get_settings(), setting_name)
        return _authorize(identity, session, request, (role,))

    return dependency
