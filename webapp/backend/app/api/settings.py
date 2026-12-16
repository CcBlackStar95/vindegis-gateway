from fastapi import APIRouter, Depends

from app.config import get_settings
from app.deps import require_panel_role
from app.models.api import SettingsOut
from app.services.auth import auth_configured

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=SettingsOut)
def read_settings(
    _: object = Depends(require_panel_role("admin")),
) -> SettingsOut:
    settings = get_settings()
    return SettingsOut(
        app_name=settings.app_name,
        environment=settings.environment,
        version="0.1.0",
        base_path=settings.base_path,
        service_root=settings.service_root,
        service_network=settings.service_network,
        gateway_container=settings.gateway_container,
        gateway_routes_path=settings.gateway_routes_path,
        tunnel_map_path=settings.tunnel_map_path,
        gateway_timeout_seconds=settings.gateway_timeout_seconds,
        compose_timeout_seconds=settings.compose_timeout_seconds,
        docker_binary=settings.docker_binary,
        keycloak_issuer=settings.issuer if auth_configured(settings) else "",
        keycloak_realm=settings.keycloak_realm,
        keycloak_client_id=settings.keycloak_client_id,
        keycloak_admin_configured=settings.keycloak_admin_configured,
        secret_key_configured=bool(settings.secret_key),
        panel_roles={
            "admin": settings.admin_role,
            "operator": settings.operator_role,
            "viewer": settings.viewer_role,
        },
        auth_configured=auth_configured(settings),
    )
