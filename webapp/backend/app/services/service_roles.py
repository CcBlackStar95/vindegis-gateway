"""Shared service-role discovery and validation for access administration."""
import re

from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.models.api import ServiceRoleOut
from app.models.db import Service
from app.services import routes as route_service

SERVICE_ROLE_RE = re.compile(r"^svc-(?P<slug>.+)-(?P<access>read|write|tunnel)$")


class UnknownServiceRole(ValueError):
    def __init__(self, roles: list[str], available: list[ServiceRoleOut]):
        super().__init__("unknown service role")
        self.roles = roles
        self.available = available


def available_services(session: Session) -> list[ServiceRoleOut]:
    services = session.exec(
        select(Service).options(selectinload(Service.endpoints)).order_by(Service.slug)
    ).all()
    available = []
    for service in services:
        read_role, write_role = route_service.service_roles(service.slug)
        tunnel_roles = route_service.service_tunnel_roles(service)
        available.append(
            ServiceRoleOut(
                service_id=service.id or 0,
                slug=service.slug,
                name=service.name,
                read_role=read_role,
                write_role=write_role,
                tunnel_role=route_service.tunnel_role(service.slug),
                tunnel_roles=tunnel_roles,
            )
        )
    return available


def allowed_service_roles(available: list[ServiceRoleOut]) -> set[str]:
    """The complete set of svc-* roles the panel may assign.

    Panel roles are global by design and never appear here: they gate the
    console across all services and are not scoped by this module. A tunnel role
    is allowed only for an endpoint that actually enables its tunnel;
    ``tunnel_role`` remains in the response for display/backward compatibility.
    """
    allowed: set[str] = set()
    for service in available:
        allowed.add(service.read_role)
        allowed.add(service.write_role)
        allowed.update(service.tunnel_roles)
    return allowed


def validate_service_roles(
    requested: list[str],
    available: list[ServiceRoleOut],
) -> list[str]:
    allowed = allowed_service_roles(available)

    cleaned: list[str] = []
    seen: set[str] = set()
    unknown: list[str] = []
    for role in requested:
        if role not in allowed or SERVICE_ROLE_RE.match(role) is None:
            unknown.append(role)
            continue
        if role not in seen:
            seen.add(role)
            cleaned.append(role)

    if unknown:
        raise UnknownServiceRole(unknown, available)
    return sorted(cleaned)
