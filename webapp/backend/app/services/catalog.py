import json
from pathlib import Path

from sqlmodel import Session, select

from app.config import get_settings
from app.models.api import EnvVarOut, ServiceDetailOut, ServiceOut
from app.models.db import EnvVar, Service
from app.services import routes as route_service
from app.services import secrets
from app.services.endpoints import default_endpoint, endpoints_out


def _json_list(raw: str) -> list:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def is_managed(service: Service) -> bool:
    return bool((service.image or "").strip())


def container_name(service: Service) -> str | None:
    return f"vindegis-{service.slug}" if is_managed(service) else None


def deploy_path(service: Service) -> str | None:
    if not is_managed(service):
        return None
    return str(Path(get_settings().service_root) / service.slug)


def to_service_out(service: Service, stack_services: set[str] | None = None) -> ServiceOut:
    endpoint = default_endpoint(service)
    managed = is_managed(service)
    service_roles = route_service.service_roles(service.slug) + route_service.service_tunnel_roles(
        service
    )
    return ServiceOut(
        id=service.id or 0,
        slug=service.slug,
        name=service.name,
        description=service.description,
        image=service.image,
        managed=managed,
        stack_service=bool(
            not managed and stack_services is not None and service.slug in stack_services
        ),
        internal_port=endpoint.internal_port,
        container_name=container_name(service),
        deploy_path=deploy_path(service),
        volumes=_json_list(service.volumes),
        command=service.command,
        healthcheck=service.healthcheck,
        advanced_yaml=service.advanced_yaml,
        restart_policy=service.restart_policy,
        enabled=service.enabled,
        tunnel_enabled=bool(endpoint.tunnel_enabled),
        route=route_service.route_out(service),
        endpoints=endpoints_out(service),
        service_roles=service_roles,
        version=service.version,
        created_at=service.created_at,
        updated_at=service.updated_at,
    )


def env_out(env: EnvVar) -> EnvVarOut:
    value = None
    if not env.is_secret:
        value = secrets.decrypt(env.value_encrypted)
    return EnvVarOut(
        key=env.key,
        is_secret=env.is_secret,
        value=value,
        value_set=True,
        updated_at=env.updated_at,
    )


def env_list(session: Session, service_id: int) -> list[EnvVar]:
    return list(
        session.exec(select(EnvVar).where(EnvVar.service_id == service_id).order_by(EnvVar.key)).all()
    )


def to_detail_out(
    service: Service,
    envs: list[EnvVar],
    stack_services: set[str] | None = None,
) -> ServiceDetailOut:
    base = to_service_out(service, stack_services)
    return ServiceDetailOut(**base.model_dump(), env=[env_out(env) for env in envs])
