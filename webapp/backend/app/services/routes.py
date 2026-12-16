import ipaddress
import json
import re
from urllib.parse import urlsplit

from app.config import get_settings
from app.models.api import EndpointIn, RouteIn, RouteOut
from app.models.db import Service
from app.services import secrets
from app.services.endpoints import (
    DEFAULT_ENDPOINT_NAME,
    default_endpoint,
    endpoint_route_name,
    endpoint_route_out,
    endpoint_tunnel_role,
    resolved_tunnel_name,
    service_endpoints,
    tunnel_role_for_name,
)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,38}[a-z0-9]$")
ENDPOINT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
TUNNEL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
NUMERIC_HOST_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|[0-9]+)$")
PREFIX_RE = re.compile(r"^/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*$")
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@+-]*$")
ROLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
REGION_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
RESTART_RE = re.compile(r"^(no|always|unless-stopped|on-failure(?::[0-9]+)?)$")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Same set as the tunnel's HOST_TARGET_ALIASES in tunnel/server_bridge.py.
# `localhost` is intentionally absent: only the host-gateway aliases are usable
# as an explicit, opt-in tunnel target for an unmanaged service.
HOST_TARGET_ALIASES = frozenset(
    {
        "host.docker.internal",
        "gateway.docker.internal",
        "host.containers.internal",
        "docker.for.mac.host.internal",
        "kubernetes.docker.internal",
    }
)

BLOCKED_UPSTREAM_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)
BLOCKED_UPSTREAM_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in (
        "127.0.0.0/8",
        "::1/128",
        "169.254.0.0/16",
        "fe80::/10",
        "0.0.0.0/32",
        "::/128",
        "100.100.100.200/32",
    )
)


class ValidationError(ValueError):
    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field


def _text(value: str | None, field: str, *, required: bool, max_length: int) -> str | None:
    if value is None or value == "":
        if required:
            raise ValidationError(f"{field} is required", field)
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string", field)
    value = value.strip()
    if not value:
        if required:
            raise ValidationError(f"{field} is required", field)
        return None
    if len(value) > max_length:
        raise ValidationError(f"{field} must be at most {max_length} characters", field)
    if CONTROL_RE.search(value):
        raise ValidationError(f"{field} contains control characters", field)
    return value


def validate_slug(value: str) -> str:
    slug = _text(value, "slug", required=True, max_length=40)
    assert slug is not None
    if not SLUG_RE.match(slug):
        raise ValidationError("slug must match [a-z0-9-], 2 to 40 characters", "slug")
    return slug


def validate_name(value: str) -> str:
    name = _text(value, "name", required=True, max_length=120)
    assert name is not None
    if "\n" in name or "\r" in name:
        raise ValidationError("name must be a single line", "name")
    return name


def validate_description(value: str | None) -> str | None:
    return _text(value, "description", required=False, max_length=2000)


def validate_image(value: str) -> str:
    if value is None or not value.strip():
        return ""
    image = _text(value, "image", required=True, max_length=512)
    assert image is not None
    if not IMAGE_RE.match(image) or ".." in image:
        raise ValidationError("image must be a valid image reference", "image")
    return image


def validate_port(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
        raise ValidationError("internal_port must be between 1 and 65535", "internal_port")
    return value


def validate_volumes(values: list[str]) -> list[str]:
    if not isinstance(values, list):
        raise ValidationError("volumes must be a list", "volumes")
    result = []
    for index, item in enumerate(values):
        if not isinstance(item, str) or not item.strip():
            raise ValidationError(f"volumes[{index}] must be a non-empty string", "volumes")
        item = item.strip()
        if len(item) > 512 or CONTROL_RE.search(item) or item.startswith("-"):
            raise ValidationError(f"volumes[{index}] is not a valid volume specification", "volumes")
        if "\\" in item or item.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", item):
            raise ValidationError(
                f"volumes[{index}] must use a named volume or a ./relative path",
                "volumes",
            )
        source = item.split(":", 1)[0]
        if source.startswith("./"):
            if any(segment == ".." for segment in source.split("/")):
                raise ValidationError(f"volumes[{index}] must not contain '..'", "volumes")
        elif not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", source):
            raise ValidationError(
                f"volumes[{index}] must use a named volume or a ./relative path",
                "volumes",
            )
        result.append(item)
    return result


def validate_command(value: str | None) -> str | None:
    return _text(value, "command", required=False, max_length=2000)


def validate_healthcheck(value: str | None) -> str | None:
    return _text(value, "healthcheck", required=False, max_length=2000)


def validate_restart_policy(value: str | None) -> str:
    policy = _text(value, "restart_policy", required=False, max_length=40) or "unless-stopped"
    if not RESTART_RE.match(policy):
        raise ValidationError(
            "restart_policy must be no, always, unless-stopped or on-failure[:N]",
            "restart_policy",
        )
    return policy


def _roles(values: list[str], field: str) -> list[str]:
    if not isinstance(values, list):
        raise ValidationError(f"{field} must be a list", field)
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not ROLE_RE.match(value):
            raise ValidationError(f"{field} contains an invalid role name", field)
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _prefix(value: str) -> str:
    prefix = _text(value, "route.prefix", required=True, max_length=200)
    assert prefix is not None
    prefix = prefix.rstrip("/") or "/"
    if prefix == "/":
        # The gateway normalizes a trailing "/" to "" and treats "/" as a
        # catch-all prefix. The panel deliberately refuses root routes so a
        # managed service cannot shadow every other route in the gateway.
        raise ValidationError("route.prefix must be a non-root path", "route.prefix")
    if not PREFIX_RE.match(prefix):
        raise ValidationError(
            "route.prefix must start with / and contain path segments without spaces",
            "route.prefix",
        )
    if any(segment in (".", "..") for segment in prefix.split("/")):
        raise ValidationError("route.prefix must not contain dot segments", "route.prefix")
    return prefix


def _upstream_host_blocked(host: str) -> bool:
    host = host.strip().rstrip(".").lower()
    if host in BLOCKED_UPSTREAM_HOSTS or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    candidates = [address]
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        candidates.append(address.ipv4_mapped)
    for candidate in candidates:
        if candidate.is_loopback or candidate.is_link_local or candidate.is_unspecified:
            return True
        if any(candidate in network for network in BLOCKED_UPSTREAM_NETWORKS):
            return True
    return False


def _upstream(value: str | None, field: str, *, required: bool) -> str | None:
    value = _text(value, field, required=required, max_length=500)
    if value is None:
        return None
    if "\n" in value or "\r" in value:
        raise ValidationError(f"{field} must be a single line", field)
    if "$" in value or "{" in value or "}" in value:
        # Gateway JSON routes interpolate ${NAME} from the nginx environment.
        # Panel-managed values must never be able to become a template.
        raise ValidationError(
            f"{field} must not contain template characters ($, {{, }})", field
        )
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValidationError(f"{field} is not a valid URL", field) from exc
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValidationError(f"{field} must be an http(s)://host URL", field)
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValidationError(f"{field} must not contain a path, query or fragment", field)
    if parsed.username or parsed.password:
        raise ValidationError(f"{field} must not contain credentials", field)
    if port is not None and not 1 <= port <= 65535:
        raise ValidationError(f"{field} port must be between 1 and 65535", field)
    if _upstream_host_blocked(parsed.hostname):
        raise ValidationError(
            f"{field} must not target loopback, link-local or metadata host {parsed.hostname}",
            field,
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def _env_name(value: str | None, field: str) -> str:
    name = _text(value, field, required=True, max_length=128)
    assert name is not None
    if not ENV_RE.match(name):
        raise ValidationError(f"{field} must match [A-Za-z_][A-Za-z0-9_]*", field)
    return name


def _s3(route: RouteIn) -> dict:
    s3 = route.s3
    if s3 is None:
        raise ValidationError("route.s3 is required for s3 routes", "route.s3")
    endpoint = _upstream(s3.endpoint, "route.s3.endpoint", required=True)
    assert endpoint is not None
    bucket = _text(s3.bucket, "route.s3.bucket", required=True, max_length=255)
    assert bucket is not None
    if not BUCKET_RE.match(bucket):
        raise ValidationError("route.s3.bucket is not a valid bucket name", "route.s3.bucket")
    region = _text(s3.region, "route.s3.region", required=False, max_length=64) or "us-east-1"
    if not REGION_RE.match(region):
        raise ValidationError("route.s3.region is not valid", "route.s3.region")
    access_env = secret_env = None
    access_key = secret_key = None
    if s3.signing:
        direct = s3.access_key is not None or s3.secret_key is not None
        env = s3.access_key_env is not None or s3.secret_key_env is not None
        if direct and env:
            raise ValidationError(
                "use either access_key/secret_key or their *_env names, not both",
                "route.s3.access_key",
            )
        if direct:
            access_key = _text(
                s3.access_key, "route.s3.access_key", required=True, max_length=512
            )
            secret_key = _text(
                s3.secret_key, "route.s3.secret_key", required=True, max_length=1024
            )
        else:
            access_env = _env_name(s3.access_key_env, "route.s3.access_key_env")
            secret_env = _env_name(s3.secret_key_env, "route.s3.secret_key_env")
    elif s3.access_key or s3.secret_key or s3.access_key_env or s3.secret_key_env:
        raise ValidationError(
            "S3 credentials require signing = true", "route.s3.signing"
        )
    presigned = bool(s3.presigned)
    presigned_passthrough = bool(s3.presigned_passthrough)
    if presigned_passthrough and not presigned:
        raise ValidationError(
            "presigned_passthrough requires presigned = true",
            "route.s3.presigned_passthrough",
        )
    if presigned and s3.virtual_host:
        raise ValidationError(
            "presigned URLs require path-style addressing",
            "route.s3.virtual_host",
        )
    return {
        "endpoint": endpoint,
        "bucket": bucket,
        "signing": bool(s3.signing),
        "virtual_host": bool(s3.virtual_host),
        "presigned": presigned,
        "presigned_passthrough": presigned_passthrough,
        "region": region,
        "access_key_env": access_env,
        "secret_key_env": secret_env,
        "access_key": access_key,
        "secret_key": secret_key,
    }


def _rate_limits(route: RouteIn) -> tuple[int | None, int | None]:
    rps = route.rate_limit_rps
    burst = route.rate_limit_burst
    if rps is not None:
        if isinstance(rps, bool) or not isinstance(rps, int) or rps < 0:
            raise ValidationError(
                "rate_limit_rps must be a non-negative integer",
                "route.rate_limit_rps",
            )
    if burst is not None:
        if isinstance(burst, bool) or not isinstance(burst, int) or burst < 1:
            raise ValidationError(
                "rate_limit_burst must be an integer greater than or equal to 1",
                "route.rate_limit_burst",
            )
        if rps is None:
            raise ValidationError(
                "rate_limit_burst requires rate_limit_rps",
                "route.rate_limit_burst",
            )
        if rps == 0:
            raise ValidationError(
                "rate_limit_burst cannot be set when rate_limit_rps is 0",
                "route.rate_limit_burst",
            )
        if burst < rps:
            raise ValidationError(
                "rate_limit_burst must be greater than or equal to rate_limit_rps",
                "route.rate_limit_burst",
            )
    return rps, burst


def validate_route(route: RouteIn) -> dict:
    if not isinstance(route, RouteIn):
        raise ValidationError("route must be an object", "route")
    prefix = _prefix(route.prefix)
    roles = _roles(route.roles, "route.roles")
    write_roles = _roles(route.write_roles, "route.write_roles")
    allow_all = bool(route.allow_all_authenticated)
    app_subpath = bool(route.app_subpath)
    rate_limit_rps, rate_limit_burst = _rate_limits(route)

    if app_subpath and route.kind == "s3":
        raise ValidationError("app_subpath is only valid on http or ws routes", "route.app_subpath")

    if allow_all and (roles or write_roles):
        raise ValidationError(
            "use roles/write_roles or allow_all_authenticated, not both",
            "route.allow_all_authenticated",
        )

    if route.kind == "tcp":
        if route.upstream or route.ws_upstream or route.s3 is not None:
            raise ValidationError(
                "tcp routes cannot have upstream, ws_upstream or s3 fields",
                "route.kind",
            )
        if route.profile is not None or route.strip_prefix or route.app_subpath:
            raise ValidationError(
                "tcp routes cannot have a profile or prefix rewriting",
                "route.kind",
            )
        if route.login:
            raise ValidationError("tcp routes cannot use browser login", "route.login")
        return {
            "kind": "tcp",
            "prefix": prefix,
            "upstream": None,
            "ws_upstream": None,
            "strip_prefix": False,
            "app_subpath": False,
            "login": False,
            "profile": None,
            "roles": [],
            "write_roles": [],
            "allow_all_authenticated": False,
            "rate_limit_rps": None,
            "rate_limit_burst": None,
            "s3": None,
        }

    if route.kind == "http":
        upstream = _upstream(route.upstream, "route.upstream", required=True)
        ws_upstream = _upstream(route.ws_upstream, "route.ws_upstream", required=False)
        if route.s3 is not None:
            raise ValidationError("s3 fields are only valid on s3 routes", "route.s3")
        if ws_upstream and not roles and not allow_all:
            raise ValidationError(
                "an http route with ws_upstream must declare roles or "
                "allow_all_authenticated = true",
                "route.roles",
            )
        profile = route.profile or "default"
        if profile not in ("default", "bulk", "stream"):
            raise ValidationError("profile must be default, bulk or stream", "route.profile")
        result = {
            "kind": "http",
            "prefix": prefix,
            "upstream": upstream,
            "ws_upstream": ws_upstream,
            "strip_prefix": bool(route.strip_prefix) or app_subpath,
            "app_subpath": app_subpath,
            "login": bool(route.login),
            "profile": profile,
            "roles": roles,
            "write_roles": write_roles,
            "allow_all_authenticated": allow_all,
            "rate_limit_rps": rate_limit_rps,
            "rate_limit_burst": rate_limit_burst,
            "s3": None,
        }
        return result

    if route.kind == "ws":
        if route.s3 is not None:
            raise ValidationError("s3 fields are only valid on s3 routes", "route.s3")
        ws_upstream = _upstream(route.ws_upstream, "route.ws_upstream", required=True)
        upstream = _upstream(route.upstream, "route.upstream", required=False)
        profile = route.profile or "stream"
        if profile != "stream":
            raise ValidationError("ws routes require profile = stream", "route.profile")
        if not roles and not allow_all:
            raise ValidationError(
                "a ws route must declare roles or allow_all_authenticated = true",
                "route.roles",
            )
        return {
            "kind": "ws",
            "prefix": prefix,
            "upstream": upstream,
            "ws_upstream": ws_upstream,
            "strip_prefix": bool(route.strip_prefix) or app_subpath,
            "app_subpath": app_subpath,
            "login": bool(route.login),
            "profile": profile,
            "roles": roles,
            "write_roles": write_roles,
            "allow_all_authenticated": allow_all,
            "rate_limit_rps": rate_limit_rps,
            "rate_limit_burst": rate_limit_burst,
            "s3": None,
        }

    if route.kind == "s3":
        if route.upstream or route.ws_upstream:
            raise ValidationError(
                "s3 routes cannot have upstream or ws_upstream",
                "route.upstream",
            )
        if route.profile is not None:
            raise ValidationError("s3 routes cannot have a profile", "route.profile")
        if route.strip_prefix:
            raise ValidationError("s3 routes cannot strip the prefix", "route.strip_prefix")
        s3 = _s3(route)
        if s3["signing"] and not roles and not allow_all:
            raise ValidationError(
                "a signing s3 route must declare roles or allow_all_authenticated = true",
                "route.roles",
            )
        return {
            "kind": "s3",
            "prefix": prefix,
            "upstream": None,
            "ws_upstream": None,
            "strip_prefix": False,
            "app_subpath": False,
            "login": bool(route.login),
            "profile": None,
            "roles": roles,
            "write_roles": write_roles,
            "allow_all_authenticated": allow_all,
            "rate_limit_rps": rate_limit_rps,
            "rate_limit_burst": rate_limit_burst,
            "s3": s3,
        }

    raise ValidationError("kind must be http, ws or s3", "route.kind")


def _endpoint_field(field: str | None, index: int) -> str:
    if field is None or field == "route":
        return f"endpoints.{index}"
    if field.startswith("route."):
        return f"endpoints.{index}.{field[len('route.'):]}"
    return f"endpoints.{index}.{field}"


def _validate_tunnel_host(
    value: str | None, index: int, tunnel_enabled: bool, image: str
) -> str | None:
    field = f"endpoints.{index}.tunnel_host"
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError("tunnel_host must be a string", field)
    text = value.strip()
    if not text:
        return None
    if not tunnel_enabled:
        raise ValidationError("tunnel_host requires tunnel_enabled = true", field)
    if image.strip():
        raise ValidationError(
            "tunnel_host is only allowed for an unmanaged service (leave image empty)",
            field,
        )
    if not get_settings().tunnel_allow_host_targets:
        raise ValidationError(
            "host tunnel targets are disabled; set TUNNEL_ALLOW_HOST_TARGETS=1",
            field,
        )
    host = text.rstrip(".").lower()
    if host not in HOST_TARGET_ALIASES:
        raise ValidationError(
            "tunnel_host must be a known host alias such as host.docker.internal",
            field,
        )
    return host


def validate_endpoint(
    endpoint: EndpointIn, index: int, service_slug: str, image: str = ""
) -> dict:
    if not isinstance(endpoint, EndpointIn):
        raise ValidationError("endpoint must be an object", f"endpoints.{index}")

    name = endpoint.name
    if not isinstance(name, str) or not ENDPOINT_NAME_RE.match(name):
        raise ValidationError(
            "name must match [a-z0-9][a-z0-9-]{0,31}",
            f"endpoints.{index}.name",
        )

    try:
        port = validate_port(endpoint.internal_port)
    except ValidationError as exc:
        raise ValidationError(exc.message, _endpoint_field(exc.field, index)) from exc

    tunnel_enabled = bool(endpoint.tunnel_enabled)
    if tunnel_enabled and NUMERIC_HOST_RE.match(service_slug.lower().rstrip(".")):
        raise ValidationError(
            "a tunnel-enabled service slug must contain a letter; numeric hosts "
            "are parsed as IP addresses",
            f"endpoints.{index}.tunnel_name",
        )
    explicit_name = endpoint.tunnel_name
    if not tunnel_enabled and explicit_name is not None:
        raise ValidationError(
            "tunnel_name must be null when tunnel_enabled is false",
            f"endpoints.{index}.tunnel_name",
        )
    if tunnel_enabled:
        if explicit_name is not None:
            tunnel_name = explicit_name
        elif name == DEFAULT_ENDPOINT_NAME:
            tunnel_name = service_slug
        else:
            tunnel_name = f"{service_slug}-{name}"
        if not TUNNEL_NAME_RE.match(tunnel_name):
            raise ValidationError(
                "tunnel_name must match [a-z0-9][a-z0-9-]{0,62}",
                f"endpoints.{index}.tunnel_name",
            )
    else:
        tunnel_name = None

    tunnel_host = _validate_tunnel_host(
        endpoint.tunnel_host, index, tunnel_enabled, image
    )

    try:
        route = validate_route(endpoint)
    except ValidationError as exc:
        raise ValidationError(exc.message, _endpoint_field(exc.field, index)) from exc

    return {
        "name": name,
        "internal_port": port,
        "tunnel_enabled": tunnel_enabled,
        "tunnel_name": tunnel_name,
        "tunnel_host": tunnel_host,
        "route": route,
    }


def validate_endpoints(
    endpoints: list[EndpointIn], service_slug: str, image: str = ""
) -> list[dict]:
    if not isinstance(endpoints, list) or not endpoints:
        raise ValidationError("at least one endpoint is required", "endpoints")

    result: list[dict] = []
    names: dict[str, int] = {}
    prefixes: dict[str, int] = {}
    tunnel_names: dict[str, int] = {}

    for index, endpoint in enumerate(endpoints):
        spec = validate_endpoint(endpoint, index, service_slug, image)
        if spec["route"]["kind"] == "tcp" and not spec["tunnel_enabled"]:
            raise ValidationError(
                "a tcp endpoint must have tunnel_enabled = true",
                f"endpoints.{index}.tunnel_enabled",
            )

        name = spec["name"]
        if name in names:
            raise ValidationError(
                f"duplicate endpoint name {name}",
                f"endpoints.{index}.name",
            )
        names[name] = index

        prefix = spec["route"]["prefix"]
        if prefix in prefixes:
            raise ValidationError(
                f"duplicate endpoint prefix {prefix}",
                f"endpoints.{index}.prefix",
            )
        prefixes[prefix] = index

        tunnel_name = spec["tunnel_name"]
        if tunnel_name is not None:
            if tunnel_name in tunnel_names:
                raise ValidationError(
                    f"duplicate resolved tunnel name {tunnel_name}",
                    f"endpoints.{index}.tunnel_name",
                )
            tunnel_names[tunnel_name] = index

        result.append(spec)

    if DEFAULT_ENDPOINT_NAME not in names:
        raise ValidationError(
            'exactly one endpoint named "default" is required',
            "endpoints",
        )
    return result


def route_field_values(route: dict) -> dict:
    s3 = route["s3"]
    return {
        "kind": route["kind"],
        "prefix": route["prefix"],
        "upstream": route["upstream"],
        "ws_upstream": route["ws_upstream"],
        "strip_prefix": route["strip_prefix"],
        "app_subpath": route["app_subpath"],
        "login": route["login"],
        "profile": route["profile"],
        "roles": json.dumps(route["roles"], separators=(",", ":")),
        "write_roles": json.dumps(route["write_roles"], separators=(",", ":")),
        "allow_all_authenticated": route["allow_all_authenticated"],
        "rate_limit_rps": route["rate_limit_rps"],
        "rate_limit_burst": route["rate_limit_burst"],
        "s3_endpoint": s3["endpoint"] if s3 else None,
        "s3_bucket": s3["bucket"] if s3 else None,
        "s3_signing": s3["signing"] if s3 else False,
        "s3_virtual_host": s3["virtual_host"] if s3 else False,
        "s3_presigned": s3["presigned"] if s3 else False,
        "s3_presigned_passthrough": s3["presigned_passthrough"] if s3 else False,
        "s3_region": s3["region"] if s3 else None,
        "s3_access_key_env": s3["access_key_env"] if s3 else None,
        "s3_secret_key_env": s3["secret_key_env"] if s3 else None,
        "s3_access_key_enc": (
            secrets.encrypt(s3["access_key"])
            if s3 and s3.get("access_key") else None
        ),
        "s3_secret_key_enc": (
            secrets.encrypt(s3["secret_key"])
            if s3 and s3.get("secret_key") else None
        ),
    }


ROUTE_COLUMN_NAMES = (
    "kind",
    "prefix",
    "upstream",
    "ws_upstream",
    "strip_prefix",
    "app_subpath",
    "login",
    "profile",
    "roles",
    "write_roles",
    "allow_all_authenticated",
    "rate_limit_rps",
    "rate_limit_burst",
    "s3_endpoint",
    "s3_bucket",
    "s3_signing",
    "s3_virtual_host",
    "s3_presigned",
    "s3_presigned_passthrough",
    "s3_region",
    "s3_access_key_env",
    "s3_secret_key_env",
    "s3_access_key_enc",
    "s3_secret_key_enc",
)


def apply_route(service, route: dict) -> None:
    for name, value in route_field_values(route).items():
        setattr(service, name, value)


def copy_route_columns(source, target) -> None:
    for name in ROUTE_COLUMN_NAMES:
        setattr(target, name, getattr(source, name))


def _json_list(raw: str) -> list:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def route_out(service: Service) -> RouteOut:
    return endpoint_route_out(default_endpoint(service))


def _render_endpoint_route(service: Service, endpoint) -> dict:
    route = {
        "name": endpoint_route_name(service.slug, endpoint),
        "prefix": endpoint.prefix,
    }
    if endpoint.login:
        route["login"] = True
    if endpoint.kind != "s3":
        if endpoint.upstream:
            route["upstream"] = endpoint.upstream
        if endpoint.ws_upstream:
            route["ws_upstream"] = endpoint.ws_upstream
        if endpoint.app_subpath:
            route["app_subpath"] = True
            route["strip_prefix"] = True
        elif endpoint.strip_prefix:
            route["strip_prefix"] = True
        if endpoint.profile and endpoint.profile != "default":
            route["profile"] = endpoint.profile
    roles = _json_list(endpoint.roles)
    write_roles = _json_list(endpoint.write_roles)
    if roles:
        route["roles"] = roles
    if write_roles:
        route["write_roles"] = write_roles
    if endpoint.allow_all_authenticated:
        route["allow_all_authenticated"] = True
    if endpoint.rate_limit_rps is not None:
        route["rate_limit_rps"] = endpoint.rate_limit_rps
    if endpoint.rate_limit_burst is not None:
        route["rate_limit_burst"] = endpoint.rate_limit_burst
    if endpoint.kind == "s3":
        s3 = {
            "endpoint": endpoint.s3_endpoint,
            "bucket": endpoint.s3_bucket,
        }
        if endpoint.s3_virtual_host:
            s3["virtual_host"] = True
        if endpoint.s3_presigned:
            s3["presigned"] = True
        if endpoint.s3_presigned_passthrough:
            s3["presigned_passthrough"] = True
        if endpoint.s3_signing:
            s3["signing"] = True
            if endpoint.s3_access_key_enc and endpoint.s3_secret_key_enc:
                try:
                    s3["access_key"] = secrets.decrypt(endpoint.s3_access_key_enc)
                    s3["secret_key"] = secrets.decrypt(endpoint.s3_secret_key_enc)
                except secrets.SecretsError as exc:
                    raise ValidationError(
                        "S3 credentials cannot be decrypted with the configured key",
                        "route.s3.access_key",
                    ) from exc
            else:
                s3["access_key"] = "${" + (endpoint.s3_access_key_env or "") + "}"
                s3["secret_key"] = "${" + (endpoint.s3_secret_key_env or "") + "}"
        if endpoint.s3_region:
            s3["region"] = endpoint.s3_region
        route["s3"] = s3
    return route


def render_document(services: list[Service]) -> list[dict]:
    document = []
    for service in sorted(services, key=lambda item: item.slug):
        if not service.enabled:
            continue
        for endpoint in service_endpoints(service):
            if endpoint.kind == "tcp":
                continue
            document.append(_render_endpoint_route(service, endpoint))
    return document


def service_roles(slug: str) -> list[str]:
    return [f"svc-{slug}-read", f"svc-{slug}-write"]


def tunnel_role(slug: str) -> str:
    """Role required by the gateway to reach the service through the tunnel.

    The default tunnel route uses ``service_role = "svc-%s-tunnel"``, so
    the panel must expose the same name for assignment.
    """
    return endpoint_tunnel_role(slug, DEFAULT_ENDPOINT_NAME)


def service_tunnel_roles(service: Service, *, enabled_only: bool = True) -> list[str]:
    del enabled_only  # only active (tunnel-enabled) endpoints have a map key
    roles: list[str] = []
    for endpoint in service_endpoints(service):
        name = resolved_tunnel_name(service.slug, endpoint)
        if name is not None:
            roles.append(tunnel_role_for_name(name))
    return roles
