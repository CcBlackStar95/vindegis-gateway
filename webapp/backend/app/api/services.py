import json
import logging
import shutil

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.models.api import (
    EnvSetIn,
    ServiceCreate,
    ServiceDetailOut,
    ServiceOut,
    ServiceUpdate,
    StackApplyOut,
)
from app.models.db import Endpoint, EnvVar, RetiredTunnelName, Service, utcnow
from app.services.endpoints import (
    DEFAULT_ENDPOINT_NAME,
    resolved_tunnel_name,
    service_endpoints,
    tunnel_role_for_name,
)
from app.services import audit as audit_service
from app.services import catalog
from app.services import compose as compose_service
from app.services import routes as route_service
from app.services import secrets
from app.services import tunnel as tunnel_service
from app.services.auth import Identity
from app.services.deployer import Deployer, get_deployer
from app.services.gateway import GatewayError, GatewayManager, get_gateway_manager
from app.services.keycloak import KeycloakError, KeycloakService, get_keycloak_admin
from app.services.stack import StackError, StackManager, get_stack_manager

log = logging.getLogger("webapp.services")

router = APIRouter(tags=["services"])


def _audit(
    session: Session,
    identity: Identity,
    action: str,
    *,
    target_id: str | None = None,
    summary: dict | None = None,
    result: str = "ok",
    error: str | None = None,
) -> None:
    audit_service.record(
        session,
        actor_sub=identity.sub,
        actor_email=identity.email,
        action=action,
        target_type="service",
        target_id=target_id,
        summary=summary,
        result=result,
        error=error,
    )


def _audit_failure(
    session: Session,
    identity: Identity,
    action: str,
    *,
    target_id: str | None,
    summary: dict,
    error: str,
) -> None:
    try:
        _audit(
            session,
            identity,
            action,
            target_id=target_id,
            summary=summary,
            result="error",
            error=error,
        )
    except Exception:
        log.exception("could not write the failed service audit entry")


def _validation_error(exc: Exception):
    return api_error(
        422,
        "validation_error",
        getattr(exc, "message", str(exc)),
        field=getattr(exc, "field", None),
    )


def _get_service(session: Session, service_id: int) -> Service:
    service = session.exec(
        select(Service)
        .where(Service.id == service_id)
        .options(selectinload(Service.endpoints))
    ).first()
    if service is None:
        raise api_error(404, "service_not_found")
    return service


def _slug_taken(session: Session, slug: str, exclude_id: int | None = None) -> bool:
    query = select(Service).where(Service.slug == slug)
    if exclude_id is not None:
        query = query.where(Service.id != exclude_id)
    return session.exec(query).first() is not None


def _prefix_taken(
    session: Session, prefix: str, exclude_service_id: int | None = None
) -> bool:
    query = select(Endpoint).where(Endpoint.prefix == prefix)
    if exclude_service_id is not None:
        query = query.where(Endpoint.service_id != exclude_service_id)
    return session.exec(query).first() is not None


def _tunnel_name_taken(
    session: Session, tunnel_name: str, exclude_service_id: int | None = None
) -> bool:
    query = select(Endpoint).where(Endpoint.tunnel_name == tunnel_name)
    if exclude_service_id is not None:
        query = query.where(Endpoint.service_id != exclude_service_id)
    return session.exec(query).first() is not None


class _TunnelNameConflict(Exception):
    def __init__(self, name: str, reason: str):
        super().__init__(name)
        self.name = name
        self.reason = reason


def _active_tunnel_names(session: Session, service_id: int, slug: str) -> set[str]:
    rows = session.exec(
        select(Endpoint).where(Endpoint.service_id == service_id)
    ).all()
    names: set[str] = set()
    for endpoint in rows:
        name = resolved_tunnel_name(slug, endpoint)
        if name is not None:
            names.add(name)
    return names


def _other_tunnel_names(session: Session, exclude_service_id: int | None) -> set[str]:
    names: set[str] = set()
    for service in session.exec(
        select(Service).options(selectinload(Service.endpoints))
    ).all():
        if exclude_service_id is not None and service.id == exclude_service_id:
            continue
        for endpoint in service_endpoints(service):
            name = resolved_tunnel_name(service.slug, endpoint)
            if name is not None:
                names.add(name)
    return names


def _check_tunnel_names(
    session: Session, names: set[str], service_id: int | None
) -> None:
    """Reject a map key bound to another service or retired for it.

    The same service may re-enable its own retired key; the tombstone is then
    removed so the name is live again.
    """
    if not names:
        return
    others = _other_tunnel_names(session, service_id)
    for name in sorted(names):
        if name in others:
            raise _TunnelNameConflict(name, "taken")
        retired = session.get(RetiredTunnelName, name)
        if retired is not None and retired.service_id != service_id:
            raise _TunnelNameConflict(name, "retired")
        if retired is not None and retired.service_id == service_id:
            session.delete(retired)


def _retire_tunnel_names(
    session: Session, names: set[str], service_id: int
) -> None:
    for name in names:
        if session.get(RetiredTunnelName, name) is None:
            session.add(RetiredTunnelName(name=name, service_id=service_id))


def _hydrate_s3_credentials(endpoints, existing) -> None:
    """Keep stored S3 secrets when an edit leaves the password blank.

    Access keys are returned to the UI (they are identifiers); secrets are not.
    A blank secret therefore means "unchanged" and is copied from the existing
    endpoint with the same name before validation.
    """
    by_name = {endpoint.name: endpoint for endpoint in existing}

    def fill(s3, old) -> None:
        if not (s3 and s3.signing and old and old.s3_signing):
            return
        old_access = None
        if old.s3_access_key_enc:
            try:
                old_access = secrets.decrypt(old.s3_access_key_enc)
            except secrets.SecretsError:
                old_access = None
        if not s3.access_key and not s3.access_key_env and old_access:
            s3.access_key = old_access
        if (not s3.secret_key and not s3.secret_key_env
                and old.s3_secret_key_enc
                and (not s3.access_key or s3.access_key == old_access)):
            s3.secret_key = secrets.decrypt(old.s3_secret_key_enc)

    for endpoint in endpoints:
        if endpoint.kind == "s3":
            fill(endpoint.s3, by_name.get(endpoint.name))


def _hydrate_route_s3(route, existing) -> None:
    old = next((item for item in existing if item.name == DEFAULT_ENDPOINT_NAME), None)
    s3 = route.s3
    if not (s3 and s3.signing and old and old.s3_signing):
        return
    if not s3.access_key and not s3.access_key_env and old.s3_access_key_enc:
        s3.access_key = secrets.decrypt(old.s3_access_key_enc)
    if not s3.secret_key and not s3.secret_key_env and old.s3_secret_key_enc:
        s3.secret_key = secrets.decrypt(old.s3_secret_key_enc)


def _endpoint_from_spec(service_id: int, spec: dict) -> Endpoint:
    endpoint = Endpoint(
        service_id=service_id,
        name=spec["name"],
        internal_port=spec["internal_port"],
        tunnel_enabled=spec["tunnel_enabled"],
        tunnel_name=spec["tunnel_name"],
        tunnel_host=spec.get("tunnel_host"),
    )
    route_service.apply_route(endpoint, spec["route"])
    return endpoint


def _endpoint_summary(service_endpoints_list) -> dict:
    return {
        "endpoint_count": len(service_endpoints_list),
        "endpoint_names": [endpoint.name for endpoint in service_endpoints_list],
    }


def _detail(session: Session, service: Service) -> ServiceDetailOut:
    return catalog.to_detail_out(
        service,
        catalog.env_list(session, service.id or 0),
        get_stack_manager().service_names(),
    )


@router.get("/services", response_model=list[ServiceOut])
def list_services(
    session: Session = Depends(get_session),
    _: object = Depends(require_panel_role("viewer")),
) -> list[ServiceOut]:
    services = session.exec(
        select(Service).options(selectinload(Service.endpoints)).order_by(Service.slug)
    ).all()
    return [
        catalog.to_service_out(service, get_stack_manager().service_names())
        for service in services
    ]


@router.get("/services/{service_id}", response_model=ServiceDetailOut)
def get_service(
    service_id: int,
    session: Session = Depends(get_session),
    _: object = Depends(require_panel_role("viewer")),
) -> ServiceDetailOut:
    return _detail(session, _get_service(session, service_id))


@router.post("/services", response_model=ServiceDetailOut, status_code=201)
def create_service(
    payload: ServiceCreate,
    session: Session = Depends(get_session),
    identity: Identity = Depends(require_panel_role("admin")),
) -> ServiceDetailOut:
    fields = payload.model_fields_set
    legacy_fields = {"route", "internal_port", "tunnel_enabled"} & fields
    use_endpoints = bool(payload.endpoints)
    try:
        slug = route_service.validate_slug(payload.slug)
        name = route_service.validate_name(payload.name)
        description = route_service.validate_description(payload.description)
        image = route_service.validate_image(payload.image)
        volumes = route_service.validate_volumes(payload.volumes)
        command = route_service.validate_command(payload.command)
        healthcheck = route_service.validate_healthcheck(payload.healthcheck)
        advanced_yaml = compose_service.validate_advanced_yaml(payload.advanced_yaml)
        restart_policy = route_service.validate_restart_policy(payload.restart_policy)

        if use_endpoints and legacy_fields:
            raise route_service.ValidationError(
                "endpoints cannot be combined with route, internal_port or tunnel_enabled",
                "endpoints",
            )
        if use_endpoints:
            specs = route_service.validate_endpoints(payload.endpoints, slug, image)
        else:
            if payload.route is None:
                raise route_service.ValidationError("route is required", "route")
            if payload.internal_port is None:
                raise route_service.ValidationError(
                    "internal_port is required", "internal_port"
                )
            port = route_service.validate_port(payload.internal_port)
            route = route_service.validate_route(payload.route)
            tunnel_enabled = bool(payload.tunnel_enabled)
            if tunnel_enabled and route_service.NUMERIC_HOST_RE.match(
                slug.lower().rstrip(".")
            ):
                raise route_service.ValidationError(
                    "a tunnel-enabled service slug must contain a letter; numeric "
                    "hosts are parsed as IP addresses",
                    "slug",
                )
            specs = [
                {
                    "name": DEFAULT_ENDPOINT_NAME,
                    "internal_port": port,
                    "tunnel_enabled": tunnel_enabled,
                    "tunnel_name": slug if tunnel_enabled else None,
                    "tunnel_host": None,
                    "route": route,
                }
            ]
        default_spec = next(item for item in specs if item["name"] == DEFAULT_ENDPOINT_NAME)
        route = default_spec["route"]
        port = default_spec["internal_port"]
        tunnel_enabled = default_spec["tunnel_enabled"]
    except (route_service.ValidationError, compose_service.ComposeError) as exc:
        _audit_failure(
            session,
            identity,
            "service.create",
            target_id=payload.slug,
            summary={"slug": payload.slug},
            error=exc.message,
        )
        raise _validation_error(exc) from exc

    if _slug_taken(session, slug):
        _audit_failure(
            session,
            identity,
            "service.create",
            target_id=slug,
            summary={"slug": slug},
            error="slug_taken",
        )
        raise api_error(409, "slug_taken", slug=slug)
    for spec in specs:
        if _prefix_taken(session, spec["route"]["prefix"]):
            _audit_failure(
                session,
                identity,
                "service.create",
                target_id=slug,
                summary={"slug": slug, "prefix": spec["route"]["prefix"]},
                error="prefix_taken",
            )
            raise api_error(409, "prefix_taken", prefix=spec["route"]["prefix"])
        if spec["tunnel_name"] and _tunnel_name_taken(session, spec["tunnel_name"]):
            _audit_failure(
                session,
                identity,
                "service.create",
                target_id=slug,
                summary={"slug": slug, "tunnel_name": spec["tunnel_name"]},
                error="tunnel_name_taken",
            )
            raise api_error(
                409, "tunnel_name_taken", tunnel_name=spec["tunnel_name"]
            )

    try:
        _check_tunnel_names(
            session,
            {spec["tunnel_name"] for spec in specs if spec["tunnel_enabled"]},
            None,
        )
    except _TunnelNameConflict as exc:
        _audit_failure(
            session,
            identity,
            "service.create",
            target_id=slug,
            summary={"slug": slug, "tunnel_name": exc.name},
            error="tunnel_name_taken" if exc.reason == "taken" else "tunnel_name_retired",
        )
        raise api_error(
            409,
            "tunnel_name_taken" if exc.reason == "taken" else "tunnel_name_retired",
            tunnel_name=exc.name,
        ) from exc

    now = utcnow()
    service = Service(
        slug=slug,
        name=name,
        description=description,
        image=image,
        internal_port=port,
        volumes=json.dumps(volumes, separators=(",", ":")),
        command=command,
        healthcheck=healthcheck,
        advanced_yaml=advanced_yaml,
        restart_policy=restart_policy,
        enabled=bool(payload.enabled),
        tunnel_enabled=tunnel_enabled,
        version=1,
        created_at=now,
        updated_at=now,
    )
    route_service.apply_route(service, route)
    session.add(service)
    try:
        session.flush()
        for spec in specs:
            session.add(_endpoint_from_spec(service.id or 0, spec))
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        _audit_failure(
            session,
            identity,
            "service.create",
            target_id=slug,
            summary={"slug": slug, "prefix": route["prefix"]},
            error="conflict",
        )
        raise api_error(409, "conflict") from exc
    service = _get_service(session, service.id or 0)

    tunnel_service.sync(session)

    _audit(
        session,
        identity,
        "service.create",
        target_id=str(service.id),
        summary={
            "slug": service.slug,
            "prefix": default_spec["route"]["prefix"],
            "kind": default_spec["route"]["kind"],
            **_endpoint_summary(service_endpoints(service)),
        },
    )
    return _detail(session, service)


@router.patch("/services/{service_id}", response_model=ServiceDetailOut)
def update_service(
    service_id: int,
    payload: ServiceUpdate,
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    keycloak: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> ServiceDetailOut:
    service = _get_service(session, service_id)
    if payload.version != service.version:
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service.id),
            summary={"slug": service.slug, "expected_version": service.version},
            error="version_conflict",
        )
        raise api_error(
            409,
            "version_conflict",
            current_version=service.version,
        )

    fields = payload.model_fields_set
    changes: dict[str, object] = {}
    endpoint_specs: list[dict] | None = None
    default_endpoint_changes: dict[str, object] = {}
    endpoints_mode = payload.endpoints is not None
    old_tunnel_names = {
        name
        for endpoint in service_endpoints(service)
        if (name := resolved_tunnel_name(service.slug, endpoint)) is not None
    }
    legacy_endpoint_fields = {"route", "internal_port", "tunnel_enabled"} & fields
    managed_env_keys = {env.key for env in catalog.env_list(session, service.id or 0)}
    try:
        if endpoints_mode and legacy_endpoint_fields:
            raise route_service.ValidationError(
                "endpoints cannot be combined with route, internal_port or tunnel_enabled",
                "endpoints",
            )
        if "name" in fields:
            changes["name"] = route_service.validate_name(payload.name or "")
        if "description" in fields:
            changes["description"] = route_service.validate_description(payload.description)
        if "image" in fields:
            changes["image"] = route_service.validate_image(payload.image or "")
        if "volumes" in fields:
            changes["volumes"] = json.dumps(
                route_service.validate_volumes(payload.volumes or []), separators=(",", ":")
            )
        if "command" in fields:
            changes["command"] = route_service.validate_command(payload.command)
        if "healthcheck" in fields:
            changes["healthcheck"] = route_service.validate_healthcheck(payload.healthcheck)
        if "advanced_yaml" in fields:
            changes["advanced_yaml"] = compose_service.validate_advanced_yaml(
                payload.advanced_yaml, managed_env_keys
            )
        if "restart_policy" in fields:
            changes["restart_policy"] = route_service.validate_restart_policy(payload.restart_policy)
        if "enabled" in fields:
            if payload.enabled is None:
                raise route_service.ValidationError("enabled must be a boolean", "enabled")
            changes["enabled"] = payload.enabled

        if endpoints_mode:
            _hydrate_s3_credentials(payload.endpoints or [], service.endpoints)
            endpoint_specs = route_service.validate_endpoints(
                payload.endpoints or [],
                service.slug,
                str(changes.get("image", service.image) or ""),
            )
            for spec in endpoint_specs:
                if _prefix_taken(
                    session, spec["route"]["prefix"], exclude_service_id=service.id
                ):
                    _audit_failure(
                        session,
                        identity,
                        "service.update",
                        target_id=str(service.id),
                        summary={"slug": service.slug, "prefix": spec["route"]["prefix"]},
                        error="prefix_taken",
                    )
                    raise api_error(
                        409, "prefix_taken", prefix=spec["route"]["prefix"]
                    )
                if spec["tunnel_name"] and _tunnel_name_taken(
                    session, spec["tunnel_name"], exclude_service_id=service.id
                ):
                    _audit_failure(
                        session,
                        identity,
                        "service.update",
                        target_id=str(service.id),
                        summary={"slug": service.slug, "tunnel_name": spec["tunnel_name"]},
                        error="tunnel_name_taken",
                    )
                    raise api_error(
                        409, "tunnel_name_taken", tunnel_name=spec["tunnel_name"]
                    )
            default_spec = next(
                item for item in endpoint_specs if item["name"] == DEFAULT_ENDPOINT_NAME
            )
            changes.update(route_service.route_field_values(default_spec["route"]))
            changes["internal_port"] = default_spec["internal_port"]
            changes["tunnel_enabled"] = default_spec["tunnel_enabled"]
        elif legacy_endpoint_fields:
            if "route" in fields:
                if payload.route is None:
                    raise route_service.ValidationError("route is required", "route")
                _hydrate_route_s3(payload.route, service.endpoints)
                route = route_service.validate_route(payload.route)
                if _prefix_taken(
                    session, route["prefix"], exclude_service_id=service.id
                ):
                    _audit_failure(
                        session,
                        identity,
                        "service.update",
                        target_id=str(service.id),
                        summary={"slug": service.slug, "prefix": route["prefix"]},
                        error="prefix_taken",
                    )
                    raise api_error(409, "prefix_taken", prefix=route["prefix"])
                route_values = route_service.route_field_values(route)
                changes.update(route_values)
                default_endpoint_changes.update(route_values)
            if "internal_port" in fields:
                port = route_service.validate_port(payload.internal_port)
                changes["internal_port"] = port
                default_endpoint_changes["internal_port"] = port
            if "tunnel_enabled" in fields:
                if payload.tunnel_enabled is None:
                    raise route_service.ValidationError(
                        "tunnel_enabled must be a boolean", "tunnel_enabled"
                    )
                tunnel_enabled = bool(payload.tunnel_enabled)
                if tunnel_enabled and route_service.NUMERIC_HOST_RE.match(
                    service.slug.lower().rstrip(".")
                ):
                    raise route_service.ValidationError(
                        "a tunnel-enabled service slug must contain a letter; "
                        "numeric hosts are parsed as IP addresses",
                        "tunnel_enabled",
                    )
                tunnel_name = service.slug if tunnel_enabled else None
                if tunnel_name and _tunnel_name_taken(
                    session, tunnel_name, exclude_service_id=service.id
                ):
                    _audit_failure(
                        session,
                        identity,
                        "service.update",
                        target_id=str(service.id),
                        summary={"slug": service.slug, "tunnel_name": tunnel_name},
                        error="tunnel_name_taken",
                    )
                    raise api_error(409, "tunnel_name_taken", tunnel_name=tunnel_name)
                changes["tunnel_enabled"] = tunnel_enabled
                default_endpoint_changes["tunnel_enabled"] = tunnel_enabled
                default_endpoint_changes["tunnel_name"] = tunnel_name
    except compose_service.EnvConflictError as exc:
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service.id),
            summary={"slug": service.slug, "keys": exc.keys},
            error=exc.message,
        )
        raise api_error(
            409,
            "env_key_conflict",
            exc.message,
            field=exc.field,
            keys=exc.keys,
        ) from exc
    except (route_service.ValidationError, compose_service.ComposeError) as exc:
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service.id),
            summary={"slug": service.slug},
            error=exc.message,
        )
        raise _validation_error(exc) from exc

    was_managed = catalog.is_managed(service)
    will_manage = bool(str(changes.get("image", service.image) or "").strip())
    if was_managed and not will_manage:
        compose_path, _ = deployer.paths(service)
        directory = compose_path.parent
        try:
            if compose_path.exists():
                deployer.destroy(service)
            if directory.exists():
                shutil.rmtree(directory)
        except Exception as exc:
            _audit_failure(
                session,
                identity,
                "service.update",
                target_id=str(service.id),
                summary={"slug": service.slug, "stage": "compose"},
                error="compose_teardown_failed",
            )
            raise api_error(502, "compose_teardown_failed", str(exc)) from exc

    values = {
        **changes,
        "version": Service.version + 1,
        "updated_at": utcnow(),
    }
    result = session.execute(
        update(Service)
        .where(Service.id == service_id, Service.version == payload.version)
        .values(**values)
    )
    if result.rowcount != 1:
        session.rollback()
        current = session.get(Service, service_id)
        current_version = current.version if current else payload.version
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service_id),
            summary={"slug": service.slug, "expected_version": payload.version},
            error="version_conflict",
        )
        raise api_error(409, "version_conflict", current_version=current_version)

    try:
        if endpoint_specs is not None:
            existing = session.exec(
                select(Endpoint).where(Endpoint.service_id == service_id)
            ).all()
            for endpoint in existing:
                session.delete(endpoint)
            session.flush()
            for spec in endpoint_specs:
                session.add(_endpoint_from_spec(service_id, spec))
        elif default_endpoint_changes:
            session.refresh(service)
            default = session.exec(
                select(Endpoint).where(
                    Endpoint.service_id == service_id,
                    Endpoint.name == DEFAULT_ENDPOINT_NAME,
                )
            ).first()
            if default is None:
                default = Endpoint(
                    service_id=service_id,
                    name=DEFAULT_ENDPOINT_NAME,
                    internal_port=service.internal_port,
                    tunnel_enabled=bool(service.tunnel_enabled),
                    tunnel_name=service.slug if service.tunnel_enabled else None,
                )
                route_service.copy_route_columns(service, default)
                session.add(default)
            for name, value in default_endpoint_changes.items():
                setattr(default, name, value)
        if not endpoints_mode:
            effective_image = str(changes.get("image", service.image) or "").strip()
            if effective_image or "tunnel_enabled" in changes:
                for endpoint in session.exec(
                    select(Endpoint).where(Endpoint.service_id == service_id)
                ).all():
                    if endpoint.tunnel_host:
                        endpoint.tunnel_host = None
                        session.add(endpoint)
        session.flush()
        new_tunnel_names = _active_tunnel_names(session, service_id, service.slug)
        _check_tunnel_names(session, new_tunnel_names, service_id)
        _retire_tunnel_names(
            session, old_tunnel_names - new_tunnel_names, service_id
        )
        session.commit()
    except _TunnelNameConflict as exc:
        session.rollback()
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service_id),
            summary={"slug": service.slug, "tunnel_name": exc.name},
            error="tunnel_name_taken" if exc.reason == "taken" else "tunnel_name_retired",
        )
        raise api_error(
            409,
            "tunnel_name_taken" if exc.reason == "taken" else "tunnel_name_retired",
            tunnel_name=exc.name,
        ) from exc
    except IntegrityError as exc:
        session.rollback()
        _audit_failure(
            session,
            identity,
            "service.update",
            target_id=str(service_id),
            summary={"slug": service.slug},
            error="conflict",
        )
        raise api_error(409, "conflict") from exc
    service = _get_service(session, service_id)

    current_tunnel_names = {
        name
        for endpoint in service_endpoints(service)
        if (name := resolved_tunnel_name(service.slug, endpoint)) is not None
    }
    removed_tunnel_names = old_tunnel_names - current_tunnel_names
    if removed_tunnel_names:
        try:
            keycloak.revoke_service_roles(
                {tunnel_role_for_name(name) for name in removed_tunnel_names}
            )
        except KeycloakError as exc:
            log.warning(
                "could not remove Keycloak tunnel roles for %s: %s",
                service.slug,
                exc.code,
            )

    tunnel_service.sync(session)

    _audit(
        session,
        identity,
        "service.update",
        target_id=str(service.id),
        summary={
            "slug": service.slug,
            "version": service.version,
            "fields": sorted(fields - {"version"}),
            **_endpoint_summary(service_endpoints(service)),
        },
    )
    return _detail(session, service)


@router.delete("/services/{service_id}", status_code=204)
def delete_service(
    service_id: int,
    version: int | None = Query(default=None),
    session: Session = Depends(get_session),
    deployer: Deployer = Depends(get_deployer),
    manager: GatewayManager = Depends(get_gateway_manager),
    stack: StackManager = Depends(get_stack_manager),
    keycloak: KeycloakService = Depends(get_keycloak_admin),
    identity: Identity = Depends(require_panel_role("admin")),
) -> Response:
    service = _get_service(session, service_id)
    if version is not None and version != service.version:
        _audit_failure(
            session,
            identity,
            "service.delete",
            target_id=str(service.id),
            summary={"slug": service.slug, "expected_version": service.version},
            error="version_conflict",
        )
        raise api_error(409, "version_conflict", current_version=service.version)

    slug = service.slug
    endpoints = service_endpoints(service)
    removed_endpoint_names = [endpoint.name for endpoint in endpoints]
    removed_roles = set(route_service.service_roles(slug))
    retired_names: set[str] = set()
    for endpoint in endpoints:
        name = resolved_tunnel_name(slug, endpoint)
        if name is not None:
            removed_roles.add(tunnel_role_for_name(name))
            retired_names.add(name)
    remaining = [
        item
        for item in session.exec(
            select(Service).options(selectinload(Service.endpoints))
        ).all()
        if item.id != service.id
    ]
    try:
        manager.apply(route_service.render_document(remaining))
    except GatewayError as exc:
        _audit_failure(
            session,
            identity,
            "service.delete",
            target_id=str(service.id),
            summary={"slug": slug, "stage": "gateway"},
            error=exc.message,
        )
        raise api_error(
            502,
            "gateway_apply_failed",
            exc.message,
            output=exc.output,
            rolled_back=exc.rolled_back,
        ) from exc

    if catalog.is_managed(service):
        compose_path, _ = deployer.paths(service)
        try:
            if compose_path.exists():
                deployer.destroy(service)
            directory = compose_path.parent
            if directory.exists():
                shutil.rmtree(directory)
        except Exception as exc:
            _audit_failure(
                session,
                identity,
                "service.delete",
                target_id=str(service.id),
                summary={"slug": slug, "stage": "compose"},
                error="compose_teardown_failed",
            )
            raise api_error(502, "compose_teardown_failed", str(exc)) from exc

    for env in catalog.env_list(session, service.id or 0):
        session.delete(env)
    _retire_tunnel_names(session, retired_names, service.id or 0)
    session.delete(service)
    session.commit()

    try:
        stack.remove_override(slug)
    except Exception:
        log.warning("could not remove the stack override for %s", slug)

    try:
        keycloak.revoke_service_roles(removed_roles)
    except KeycloakError as exc:
        log.warning("could not remove Keycloak roles for %s: %s", slug, exc.code)

    tunnel_service.sync(session)

    _audit(
        session,
        identity,
        "service.delete",
        target_id=str(service_id),
        summary={
            "slug": slug,
            "endpoint_count": len(removed_endpoint_names),
            "endpoint_names": removed_endpoint_names,
        },
    )
    return Response(status_code=204)


@router.put("/services/{service_id}/env", response_model=ServiceDetailOut)
def replace_env(
    service_id: int,
    payload: EnvSetIn,
    session: Session = Depends(get_session),
    identity: Identity = Depends(require_panel_role("admin")),
) -> ServiceDetailOut:
    service = _get_service(session, service_id)
    existing = {
        env.key: {
            "value_encrypted": env.value_encrypted,
            "updated_at": env.updated_at,
            "is_secret": bool(env.is_secret),
        }
        for env in catalog.env_list(session, service.id or 0)
    }
    entries: list[tuple[str, str | None, bool]] = []
    seen: set[str] = set()
    try:
        for index, item in enumerate(payload.vars):
            key = item.key.strip()
            if not route_service.ENV_RE.match(key) or len(key) > 128:
                raise route_service.ValidationError(
                    f"vars[{index}].key must match [A-Za-z_][A-Za-z0-9_]*",
                    f"vars[{index}].key",
                )
            if key in seen:
                raise route_service.ValidationError(f"duplicate env key {key}", f"vars[{index}].key")
            seen.add(key)
            value = item.value
            is_secret = bool(item.is_secret)
            if value is None:
                previous = existing.get(key)
                if previous is None or not previous["is_secret"] or not is_secret:
                    raise route_service.ValidationError(
                        f"vars[{index}].value is required unless an existing secret is "
                        "kept with is_secret=true",
                        f"vars[{index}].value",
                    )
            else:
                if len(value) > 16384:
                    raise route_service.ValidationError(
                        f"vars[{index}].value must be a string of at most 16384 characters",
                        f"vars[{index}].value",
                    )
                if "\x00" in value or "\r" in value or "\n" in value:
                    raise route_service.ValidationError(
                        f"vars[{index}].value must not contain newlines or NUL",
                        f"vars[{index}].value",
                    )
            entries.append((key, value, is_secret))
    except route_service.ValidationError as exc:
        _audit_failure(
            session,
            identity,
            "service.env",
            target_id=str(service.id),
            summary={"slug": service.slug},
            error=exc.message,
        )
        raise _validation_error(exc) from exc

    advanced_keys = compose_service.advanced_env_keys(service.advanced_yaml)
    conflicts = sorted(seen & advanced_keys)
    if conflicts:
        names = ", ".join(conflicts)
        message = f"environment keys are already defined in advanced_yaml.environment: {names}"
        _audit_failure(
            session,
            identity,
            "service.env",
            target_id=str(service.id),
            summary={"slug": service.slug, "keys": conflicts},
            error=message,
        )
        raise api_error(
            409,
            "env_key_conflict",
            message,
            field="vars",
            keys=conflicts,
        )

    for env in catalog.env_list(session, service.id or 0):
        session.delete(env)
    session.flush()
    now = utcnow()
    for key, value, is_secret in entries:
        if value is None:
            value_encrypted = existing[key]["value_encrypted"]
            updated_at = existing[key]["updated_at"]
        else:
            value_encrypted = secrets.encrypt(value)
            updated_at = now
        session.add(
            EnvVar(
                service_id=service.id or 0,
                key=key,
                value_encrypted=value_encrypted,
                is_secret=is_secret,
                updated_at=updated_at,
            )
        )
    service.version += 1
    service.updated_at = now
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(service)

    _audit(
        session,
        identity,
        "service.env",
        target_id=str(service.id),
        summary={
            "slug": service.slug,
            "keys": [key for key, _, _ in entries],
            "secrets": [key for key, _, is_secret in entries if is_secret],
        },
    )
    return _detail(session, service)


@router.post("/services/{service_id}/env/stack", response_model=StackApplyOut)
def apply_stack_env(
    service_id: int,
    session: Session = Depends(get_session),
    stack: StackManager = Depends(get_stack_manager),
    identity: Identity = Depends(require_panel_role("admin")),
) -> StackApplyOut:
    service = _get_service(session, service_id)
    envs = catalog.env_list(session, service.id or 0)
    try:
        result = stack.apply_env(service, envs)
    except StackError as exc:
        _audit_failure(
            session,
            identity,
            "service.env.stack",
            target_id=str(service.id),
            summary={"slug": service.slug, "target": service.slug},
            error=exc.message,
        )
        raise api_error(exc.status_code, exc.code, exc.message, output=exc.output) from exc
    _audit(
        session,
        identity,
        "service.env.stack",
        target_id=str(service.id),
        summary={"slug": service.slug, "target": result.target, "state": result.state},
    )
    return StackApplyOut(
        service_id=service.id or 0,
        target=result.target,
        state=result.state,
        output=result.output,
    )
