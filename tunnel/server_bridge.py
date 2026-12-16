#!/usr/bin/env python3
"""Server bridge: WebSocket <-> raw TCP.

Accepts WebSocket connections from the gateway on /<prefix>/<service>, verifies
the gateway assertion header, opens a TCP connection to the configured target
and relays bytes in both directions. One WebSocket binary message maps to one
chunk; the tunnel is protocol-agnostic and carries TCP framing opaquely.

Targets must be service DNS names on the container network. Host aliases
(localhost, *.localhost, host.docker.internal, gateway.docker.internal,
host.containers.internal, docker.for.mac.host.internal,
kubernetes.docker.internal) and IPv4/IPv6 literals are rejected so the tunnel
cannot reach host services.

Environment:
  GATEWAY_TUNNEL_SECRET   required; requests must carry X-Gateway-Secret with it.
  GATEWAY_TUNNEL_SECRET_PREVIOUS
                           optional comma-separated list accepted during a
                           rotation overlap (the gateway still sends the current
                           secret).
  ALLOW_UPSTREAM_SECRET_FOR_TUNNEL
                           temporary M1 migration (default off): when no tunnel
                           secret is set, accept GATEWAY_UPSTREAM_SECRET for one
                           release.
  TUNNEL_SERVICES          service=host:port[,...] (default mongo=mongodb:27017)
  TUNNEL_MAP_FILE          optional JSON service map watched every second; entries
                           merge over TUNNEL_SERVICES. Unset keeps the static map.
  TUNNEL_PATH_PREFIX       default /tunnel
  TUNNEL_MAX_AGE           seconds, default 1800 (jittered +/-10%; 0 disables)
  TUNNEL_MAX_PER_IDENTITY  concurrent connections per identity, default 10
  TUNNEL_MAX_FRAME_BYTES   largest accepted WebSocket message, default 64 MiB
  PORT                     default 8080
"""
import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import random
import re
import socket
import stat
import sys
import time

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

LOG = logging.getLogger("tunnel")


def env_int(name, default):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        sys.exit(f"{name} must be an integer (got {raw!r})")


_PLACEHOLDER_MARKERS = (
    "generate-a-",
    "change-me",
    "changeme",
    "replace-with",
    "replace-the",
    "example",
    "placeholder",
    "your-secret",
)
_LEGACY_MARKERS = ("1", "true", "yes")


def _env_list(environ, name):
    raw = environ.get(name, "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def _validate_secret(value, name):
    if len(value) < 16 or any(
        marker in value.lower() for marker in _PLACEHOLDER_MARKERS
    ):
        raise ValueError(
            f"{name} must be a real value of at least 16 characters "
            "(generate one with: openssl rand -hex 32)"
        )


def load_secrets(environ):
    """Return (accepted_secrets, legacy_upstream_secret_used).

    The receiver accepts the current tunnel secret plus an optional
    GATEWAY_TUNNEL_SECRET_PREVIOUS comma list. The application-upstream secret
    is accepted only when ALLOW_UPSTREAM_SECRET_FOR_TUNNEL is explicitly set and
    no tunnel secret is configured (temporary M1 migration).
    """
    current = _env_list(environ, "GATEWAY_TUNNEL_SECRET")
    previous = _env_list(environ, "GATEWAY_TUNNEL_SECRET_PREVIOUS")
    legacy = environ.get("ALLOW_UPSTREAM_SECRET_FOR_TUNNEL", "").strip().lower()
    strict = environ.get("GATEWAY_STRICT_STARTUP", "").strip().lower()
    if strict in _LEGACY_MARKERS and legacy in _LEGACY_MARKERS:
        raise ValueError(
            "GATEWAY_STRICT_STARTUP forbids ALLOW_UPSTREAM_SECRET_FOR_TUNNEL"
        )
    legacy_used = False
    if not current:
        upstream = environ.get("GATEWAY_UPSTREAM_SECRET", "").strip()
        if legacy in _LEGACY_MARKERS and upstream:
            current = [upstream]
            legacy_used = True
        else:
            raise ValueError(
                "GATEWAY_TUNNEL_SECRET is required (or set "
                "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL=1 with "
                "GATEWAY_UPSTREAM_SECRET for a temporary legacy migration)"
            )
    for value in current:
        _validate_secret(value, "GATEWAY_TUNNEL_SECRET")
    for value in previous:
        _validate_secret(value, "GATEWAY_TUNNEL_SECRET_PREVIOUS")
    accepted = []
    for value in current + previous:
        if value not in accepted:
            accepted.append(value)
    return accepted, legacy_used


try:
    SECRETS, LEGACY_UPSTREAM_SECRET = load_secrets(os.environ)
except ValueError as exc:
    sys.exit(str(exc))

SECRET = SECRETS[0]
if LEGACY_UPSTREAM_SECRET:
    LOG.warning(
        "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL is enabled: the tunnel accepts "
        "GATEWAY_UPSTREAM_SECRET; give the tunnel its own GATEWAY_TUNNEL_SECRET "
        "and remove this flag"
    )

def env_flag(name, default=False):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


STRICT = env_flag("GATEWAY_STRICT_STARTUP")
ENFORCE_TOKEN_EXP = env_flag("TUNNEL_ENFORCE_TOKEN_EXP", STRICT)
TOKEN_EXP_GRACE = 10

PREFIX = "/" + os.environ.get("TUNNEL_PATH_PREFIX", "/tunnel").strip("/")
MAX_AGE = env_int("TUNNEL_MAX_AGE", 1800)
MAX_PER_IDENTITY = env_int("TUNNEL_MAX_PER_IDENTITY", 10)
MAX_FRAME = env_int("TUNNEL_MAX_FRAME_BYTES", 64 * 1024 * 1024)
if MAX_FRAME <= 0:
    sys.exit("TUNNEL_MAX_FRAME_BYTES must be positive")
PORT = env_int("PORT", 8080)


HOST_ALIASES = {
    "localhost",
    "host.docker.internal",
    "gateway.docker.internal",
    "host.containers.internal",
    "docker.for.mac.host.internal",
    "kubernetes.docker.internal",
}
# Explicit opt-in for single-port host targets. `localhost` always stays
# blocked; the host-gateway aliases are allowed only when the operator enables
# them, because the target then lives on the Docker host rather than on the
# service network. The map still binds exactly one host:port per tunnel.
ALLOW_HOST_TARGETS = os.environ.get("TUNNEL_ALLOW_HOST_TARGETS", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
HOST_TARGET_ALIASES = HOST_ALIASES - {"localhost"}
# Cloud metadata endpoints must never be reachable through the tunnel.
METADATA_HOSTS = {
    "metadata",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
    "metadata.azure.internal",
    "metadata.azure.com",
    "metadata.tencentyun.com",
    "metadata.aws.internal",
}
TARGET_HINT = "use a service DNS name (no host aliases or IP literals)"

# An IPv4 literal embedded in a DNS name (nip.io/xip.io/sslip.io style) is an
# alias for an address, not a service name.
_EMBEDDED_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?:\.|$)")
# libc also accepts singleton decimal/hex forms (2130706433, 0x7f000001).
_NUMERIC_HOST = re.compile(r"^(?:0[xX][0-9a-fA-F]+|[0-9]+)$")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _forbidden_address(address):
    return (
        address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
        or (address.version == 4 and address in _CGNAT)
    )


def _unsafe_address(host):
    """Return the first resolved address the tunnel must not reach, or None.

    Names that do not resolve here are allowed: they are usually resolved only
    inside the tunnel's container network, and the connect attempt fails closed.
    Loopback, link-local (cloud metadata), multicast, unspecified and reserved
    ranges are refused. Private ranges are allowed because that is where Docker
    and Kubernetes service DNS normally points.
    """
    if "." not in host:
        return None
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return None
    for family, _, _, _, sockaddr in infos:
        del family
        try:
            address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
        except ValueError:
            continue
        if _forbidden_address(address):
            return address
    return None


def validate_target_host(host):
    """Return a usable target host or raise ValueError.

    The tunnel may only target service DNS names on the container network.
    Localhost-style aliases, literal addresses, metadata names, embedded-IP
    DNS aliases and names resolving to loopback/link-local metadata are refused.
    """
    if not isinstance(host, str):
        raise ValueError(f"target host must be a string; {TARGET_HINT}")
    if not host or any(char.isspace() for char in host):
        raise ValueError(
            f"target host {host!r} is empty or contains whitespace; {TARGET_HINT}"
        )
    if any(ord(char) < 0x20 or ord(char) == 0x7F or ord(char) > 0x7E for char in host):
        raise ValueError(
            f"target host {host!r} contains non-ASCII or control characters; "
            f"{TARGET_HINT}"
        )
    normalized = host.lower().rstrip(".")
    if _NUMERIC_HOST.match(normalized):
        raise ValueError(
            f"target host {host!r} is a numeric IP literal; {TARGET_HINT}"
        )
    if normalized in HOST_ALIASES or normalized.endswith(".localhost"):
        if not (ALLOW_HOST_TARGETS and normalized in HOST_TARGET_ALIASES):
            raise ValueError(
                f"target host {host!r} is a local/host alias; {TARGET_HINT}"
                " (or set TUNNEL_ALLOW_HOST_TARGETS=1 for a known host-gateway alias)"
            )
    if normalized in METADATA_HOSTS:
        raise ValueError(
            f"target host {host!r} is a metadata name; {TARGET_HINT}"
        )
    if _EMBEDDED_IPV4.match(normalized):
        raise ValueError(
            f"target host {host!r} embeds an IP literal; {TARGET_HINT}"
        )
    try:
        ipaddress.ip_address(normalized.strip("[]"))
    except ValueError:
        pass
    else:
        raise ValueError(
            f"target host {host!r} is an IP literal; {TARGET_HINT}"
        )
    unsafe = _unsafe_address(normalized)
    if unsafe is not None:
        raise ValueError(
            f"target host {host!r} resolves to a forbidden address {unsafe}; "
            f"{TARGET_HINT}"
        )
    return host


def parse_services(raw):
    services = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, sep, target = item.partition("=")
        name, target = name.strip(), target.strip()
        if not sep or not name:
            sys.exit(f"TUNNEL_SERVICES: bad entry {item!r}")
        host, sep, port = target.rpartition(":")
        if not sep or not host:
            sys.exit(f"TUNNEL_SERVICES: target must be host:port (got {target!r})")
        try:
            host = validate_target_host(host)
        except ValueError as exc:
            sys.exit(f"TUNNEL_SERVICES: {exc}")
        try:
            port = int(port)
        except ValueError:
            sys.exit(f"TUNNEL_SERVICES: bad port in {target!r}")
        services[name] = (host, port)
    if not services:
        sys.exit("TUNNEL_SERVICES is empty")
    return services


ENV_SERVICES = parse_services(os.environ.get("TUNNEL_SERVICES", "mongo=mongodb:27017"))
SERVICES = dict(ENV_SERVICES)
MAP_FILE = os.environ.get("TUNNEL_MAP_FILE", "").strip()
MAP_POLL_SECONDS = 1.0
active = {}


def _valid_service_name(name):
    return (
        isinstance(name, str)
        and bool(name)
        and "/" not in name
        and name not in {".", ".."}
        and not any(char.isspace() for char in name)
    )


def parse_map(raw):
    """Validate a panel-written map: {"version": 1, "services": {...}}."""
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError("top level must be an object")
    version = document.get("version")
    if isinstance(version, bool) or version != 1:
        raise ValueError("version must be 1")
    entries = document.get("services")
    if not isinstance(entries, dict):
        raise ValueError("services must be an object")
    services = {}
    for name, target in entries.items():
        if not _valid_service_name(name):
            raise ValueError(f"invalid service name {name!r}")
        if not isinstance(target, dict):
            raise ValueError(f"service {name!r} must be an object")
        host = target.get("host")
        port = target.get("port")
        try:
            host = validate_target_host(host)
        except ValueError as exc:
            raise ValueError(f"service {name!r}: {exc}") from exc
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError(f"service {name!r} has an invalid port")
        services[name] = (host, port)
    return services


def merged_services(file_services):
    merged = dict(ENV_SERVICES)
    merged.update(file_services)
    return merged


def describe_services(services):
    return (
        ", ".join(
            f"{name}->{host}:{port}" for name, (host, port) in sorted(services.items())
        )
        or "(none)"
    )


def apply_services(services, reason):
    global SERVICES
    SERVICES = dict(services)
    LOG.info("service map updated (%s): %s", reason, describe_services(SERVICES))


def read_map_file():
    # utf-8-sig tolerates a BOM if an operator edits the file by hand.
    with open(MAP_FILE, "r", encoding="utf-8-sig") as handle:
        return parse_map(handle.read())


def map_signature(path=None):
    target = path or MAP_FILE
    try:
        if os.path.islink(target):
            return ("error", "tunnel map must not be a symlink")
        info = os.stat(target)
        if not stat.S_ISREG(info.st_mode):
            return ("error", "tunnel map is not a regular file")
        with open(target, "rb") as handle:
            data = handle.read()
    except FileNotFoundError:
        return ("missing",)
    except OSError as exc:
        return ("error", str(exc))
    return (hashlib.sha256(data).hexdigest(), info.st_size)


def prime_map():
    """Load the map before serving and return its signature for the watcher."""
    signature = map_signature()
    if signature[0] == "missing":
        LOG.info("tunnel map %s not found; using TUNNEL_SERVICES", MAP_FILE)
        return signature
    if signature[0] == "error":
        LOG.warning("cannot stat tunnel map %s: %s; using TUNNEL_SERVICES",
                    MAP_FILE, signature[1])
        return signature
    try:
        file_services = read_map_file()
    except Exception as exc:  # noqa: BLE001 - keep the last good (env) map
        LOG.warning("ignoring invalid tunnel map %s: %s", MAP_FILE, exc)
        return signature
    apply_services(merged_services(file_services), f"map file {MAP_FILE}")
    return signature


async def watch_map_file(initial_signature):
    last_signature = initial_signature
    last_error = None
    while True:
        try:
            signature = map_signature()
            if signature != last_signature:
                last_signature = signature
                if signature[0] == "missing":
                    last_error = None
                    apply_services(ENV_SERVICES, "map file removed; using TUNNEL_SERVICES")
                elif signature[0] == "error":
                    if signature[1] != last_error:
                        LOG.warning("cannot stat tunnel map %s: %s", MAP_FILE, signature[1])
                        last_error = signature[1]
                else:
                    try:
                        file_services = await asyncio.to_thread(read_map_file)
                    except Exception as exc:  # noqa: BLE001 - keep last good map
                        if str(exc) != last_error:
                            LOG.warning("ignoring invalid tunnel map %s: %s", MAP_FILE, exc)
                            last_error = str(exc)
                    else:
                        last_error = None
                        apply_services(merged_services(file_services), f"map file {MAP_FILE}")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the watcher must not die
            LOG.exception("tunnel map watcher failed")
        await asyncio.sleep(MAP_POLL_SECONDS)


def service_for(path):
    path = path.split("?", 1)[0]
    base = PREFIX + "/"
    if not path.startswith(base):
        return None
    name = path[len(base):].split("/", 1)[0]
    return name or None


def identity_for(connection, request):
    user = request.headers.get("X-User")
    if user:
        return "user:" + user
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return "ip:" + forwarded.split(",")[0].strip()
    peer = connection.remote_address
    return "ip:" + (peer[0] if peer else "unknown")


def _secret_matches(provided):
    """Constant-time check against the accepted current + previous secrets."""
    if not isinstance(provided, str):
        return False
    provided_bytes = provided.encode("utf-8", "surrogateescape")
    return any(
        hmac.compare_digest(provided_bytes, secret.encode("utf-8"))
        for secret in SECRETS
    )


async def guard(connection, request):
    if request.path.split("?", 1)[0] == "/healthz":
        return connection.respond(200, "ok\n")

    provided = request.headers.get("X-Gateway-Secret", "")
    if not _secret_matches(provided):
        LOG.warning("rejected handshake without a valid gateway secret (peer=%s)",
                    connection.remote_address)
        return connection.respond(403, "forbidden\n")

    token_exp = 0
    raw_exp = request.headers.get("X-Token-Exp", "")
    if raw_exp:
        try:
            token_exp = int(raw_exp)
        except ValueError:
            token_exp = 0
    if ENFORCE_TOKEN_EXP and token_exp > 0 and token_exp + TOKEN_EXP_GRACE <= time.time():
        LOG.warning("rejected handshake with an expired access token (peer=%s)",
                    connection.remote_address)
        return connection.respond(403, "access token expired\n")
    connection.gw_token_exp = token_exp

    service = service_for(request.path)
    if service not in SERVICES:
        return connection.respond(404, "unknown service\n")

    who = identity_for(connection, request)
    if MAX_PER_IDENTITY > 0 and active.get(who, 0) >= MAX_PER_IDENTITY:
        LOG.warning("rejected %s for %s: connection cap reached", who, service)
        return connection.respond(429, "too many connections\n")

    return None


async def open_target(host, port):
    """Resolve once, reject unsafe addresses, and connect to the resolved IP.

    Pinning the address avoids a second resolver lookup (DNS rebinding) between
    validation and connect. Private service addresses stay allowed.
    """
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    last_error = None
    for family, _, _, _, sockaddr in infos:
        try:
            address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
        except ValueError:
            continue
        if _forbidden_address(address):
            continue
        try:
            return await asyncio.open_connection(sockaddr[0], port, family=family)
        except OSError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise OSError("target resolves only to forbidden addresses")


def effective_max_age(max_age, token_exp, now, enforce):
    """Cap the stream age by the verified access-token expiry when enforced."""
    if not enforce or token_exp <= 0:
        return max_age
    remaining = max(0.0, token_exp + TOKEN_EXP_GRACE - now)
    if max_age <= 0 or remaining < max_age:
        return remaining
    return max_age


async def relay(websocket):
    request = websocket.request
    service = service_for(request.path)
    target = SERVICES.get(service)
    if target is None:
        await websocket.close(1011, "unknown service")
        return
    who = identity_for(websocket, request)
    host, port = target
    active[who] = active.get(who, 0) + 1
    tracker = None
    writer = None
    try:
        try:
            reader, writer = await asyncio.wait_for(
                open_target(host, port), timeout=10
            )
        except (OSError, asyncio.TimeoutError) as exc:
            LOG.warning("cannot connect %s at %s:%s: %s", service, host, port, exc)
            await websocket.close(1011, "upstream unavailable")
            return

        LOG.info("open service=%s identity=%s peer=%s", service, who, websocket.remote_address[0])

        token_exp = getattr(websocket, "gw_token_exp", 0)
        max_age = effective_max_age(
            MAX_AGE, token_exp, time.time(), ENFORCE_TOKEN_EXP
        )
        if ENFORCE_TOKEN_EXP and token_exp > 0 and max_age <= 0:
            await websocket.close(1001, "access token expired")
            return
        if max_age > 0:
            age = max_age * random.uniform(0.9, 1.1)

            async def expire():
                await asyncio.sleep(age)
                await websocket.close(1001, "maximum connection age")

            tracker = asyncio.create_task(expire())

        async def ws_to_tcp():
            async for message in websocket:
                if isinstance(message, str):
                    raise ValueError("text frames are not supported")
                writer.write(message)
                await writer.drain()

        async def tcp_to_ws():
            while True:
                data = await reader.read(65536)
                if not data:
                    return
                await websocket.send(data)

        tasks = {asyncio.create_task(ws_to_tcp()), asyncio.create_task(tcp_to_ws())}
        if tracker is not None:
            tasks.add(tracker)
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            error = task.exception()
            if error:
                raise error
    except ValueError as exc:
        await websocket.close(1003, str(exc))
    except ConnectionClosed:
        pass
    except Exception as exc:  # noqa: BLE001 - a bridge must not die on one stream
        LOG.exception("relay error: %s", exc)
        with contextlib.suppress(Exception):
            await websocket.close(1011, "relay error")
    finally:
        if tracker is not None:
            tracker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await tracker
        if writer is not None:
            # A stalled peer may never drain the send buffer; abort instead of
            # waiting for a graceful close so the identity slot is released.
            with contextlib.suppress(Exception):
                writer.transport.abort()
            with contextlib.suppress(Exception):
                writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), 1)
        active[who] = active.get(who, 1) - 1
        if active[who] <= 0:
            active.pop(who, None)
        LOG.info("close service=%s identity=%s", service, who)


async def main():
    if ALLOW_HOST_TARGETS:
        LOG.warning(
            "TUNNEL_ALLOW_HOST_TARGETS=1: known host-gateway aliases are allowed "
            "as tunnel targets; keep the host firewall authoritative"
        )
    watcher = None
    if MAP_FILE:
        watcher = asyncio.create_task(watch_map_file(prime_map()))
    try:
        server = await serve(
            relay,
            "0.0.0.0",
            PORT,
            process_request=guard,
            compression=None,
            max_size=MAX_FRAME,
            ping_interval=20,
        )
        LOG.info(
            "listening on %s prefix=%s services=%s",
            PORT,
            PREFIX,
            describe_services(SERVICES),
        )
        try:
            await server.serve_forever()
        finally:
            server.close()
            await server.wait_closed()
    finally:
        if watcher is not None:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await watcher


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    asyncio.run(main())
