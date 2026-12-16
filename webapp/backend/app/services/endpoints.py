"""Endpoint helpers shared by route, compose and tunnel rendering.

The endpoint table is the source of truth, but the legacy service columns are
kept synchronized for the default endpoint. Direct ORM ``Service`` objects
(created in tests or by older callers) may have no endpoint rows, so every
helper falls back to a synthesized default endpoint built from those columns.
"""

import json

from app.models.api import EndpointOut, RouteOut, S3Out
from app.models.db import Service
from app.services import secrets

DEFAULT_ENDPOINT_NAME = "default"


def _json_list(raw: str | None) -> list:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


class LegacyEndpoint:
    """A default endpoint projected from a service's legacy route columns."""

    def __init__(self, service: Service):
        self._service = service
        self.id = None
        self.name = DEFAULT_ENDPOINT_NAME
        self.internal_port = service.internal_port
        self.tunnel_enabled = bool(service.tunnel_enabled)
        self.tunnel_name = service.slug if service.tunnel_enabled else None
        self.tunnel_host = None

    def __getattr__(self, item: str):
        return getattr(self._service, item)


def _sort_key(endpoint) -> tuple[bool, str]:
    return (endpoint.name != DEFAULT_ENDPOINT_NAME, endpoint.name)


def service_endpoints(service: Service) -> list:
    """Return the service's endpoints, or one synthesized default endpoint."""
    try:
        endpoints = service.endpoints
    except Exception:
        endpoints = None
    if endpoints:
        return sorted(endpoints, key=_sort_key)
    return [LegacyEndpoint(service)]


def default_endpoint(service: Service):
    for endpoint in service_endpoints(service):
        if endpoint.name == DEFAULT_ENDPOINT_NAME:
            return endpoint
    return service_endpoints(service)[0]


def resolved_tunnel_name(service_slug: str, endpoint) -> str | None:
    if not endpoint.tunnel_enabled:
        return None
    if endpoint.tunnel_name:
        return endpoint.tunnel_name
    if endpoint.name == DEFAULT_ENDPOINT_NAME:
        return service_slug
    return f"{service_slug}-{endpoint.name}"


def endpoint_route_name(service_slug: str, endpoint) -> str:
    if endpoint.name == DEFAULT_ENDPOINT_NAME:
        return service_slug
    return f"{service_slug}-{endpoint.name}"


def endpoint_tunnel_role(service_slug: str, endpoint_name: str) -> str:
    if endpoint_name == DEFAULT_ENDPOINT_NAME:
        return f"svc-{service_slug}-tunnel"
    return f"svc-{service_slug}-{endpoint_name}-tunnel"


def tunnel_role_for_name(tunnel_name: str) -> str:
    """Gateway role for a resolved tunnel name (the map/path key)."""
    return f"svc-{tunnel_name}-tunnel"


def endpoint_route_out(endpoint) -> RouteOut:
    s3 = None
    if endpoint.kind == "s3":
        access_key = None
        if endpoint.s3_access_key_enc:
            try:
                access_key = secrets.decrypt(endpoint.s3_access_key_enc)
            except secrets.SecretsError:
                access_key = None
        s3 = S3Out(
            endpoint=endpoint.s3_endpoint or "",
            bucket=endpoint.s3_bucket or "",
            signing=endpoint.s3_signing,
            virtual_host=endpoint.s3_virtual_host,
            presigned=endpoint.s3_presigned,
            presigned_passthrough=endpoint.s3_presigned_passthrough,
            region=endpoint.s3_region or "us-east-1",
            access_key_env=endpoint.s3_access_key_env,
            secret_key_env=endpoint.s3_secret_key_env,
            access_key=access_key,
            access_key_set=bool(endpoint.s3_access_key_enc),
            secret_key_set=bool(endpoint.s3_secret_key_enc),
        )
    return RouteOut(
        prefix=endpoint.prefix,
        kind=endpoint.kind,
        upstream=endpoint.upstream,
        ws_upstream=endpoint.ws_upstream,
        strip_prefix=endpoint.strip_prefix,
        app_subpath=endpoint.app_subpath,
        login=endpoint.login,
        profile=endpoint.profile,
        roles=_json_list(endpoint.roles),
        write_roles=_json_list(endpoint.write_roles),
        allow_all_authenticated=endpoint.allow_all_authenticated,
        rate_limit_rps=endpoint.rate_limit_rps,
        rate_limit_burst=endpoint.rate_limit_burst,
        s3=s3,
    )


def endpoint_out(endpoint, service_slug: str) -> EndpointOut:
    route = endpoint_route_out(endpoint)
    return EndpointOut(
        id=endpoint.id or 0,
        name=endpoint.name,
        internal_port=endpoint.internal_port,
        tunnel_enabled=bool(endpoint.tunnel_enabled),
        tunnel_name=resolved_tunnel_name(service_slug, endpoint),
        tunnel_host=getattr(endpoint, "tunnel_host", None),
        **route.model_dump(),
    )


def endpoints_out(service: Service) -> list[EndpointOut]:
    return [endpoint_out(endpoint, service.slug) for endpoint in service_endpoints(service)]
