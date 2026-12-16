"""Local HTTP/1.1 and WebSocket proxy for non-tunnel gateway routes.

The listener binds a local port, forwards each request to
``GATEWAY_HTTP_URL + endpoint.prefix`` over TLS, and injects the client's
Keycloak access token. It is a reverse proxy for exactly one configured route,
never an open forward proxy: the target host is always the configured gateway.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ssl
from typing import Protocol
from urllib.parse import urlsplit

from .config import BridgeConfig, HttpService

LOG = logging.getLogger("client-http-proxy")

MAX_HEADER_BYTES = 64 * 1024
HEADER_TIMEOUT = 30.0
CONNECT_TIMEOUT = 15.0
STREAM_CHUNK = 64 * 1024

HOP_BY_HOP = {
    "connection",
    "proxy-connection",
    "keep-alive",
    "te",
    "trailer",
    "proxy-authenticate",
    "proxy-authorization",
}

SAFE_WS_HEADERS = {
    "origin",
    "cookie",
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-protocol",
    "sec-websocket-extensions",
    "user-agent",
}


class TokenProvider(Protocol):
    async def get(self, force: bool = False) -> str | None: ...


class _Request:
    __slots__ = ("method", "target", "version", "headers")

    def __init__(self, method: str, target: str, version: str, headers):
        self.method = method
        self.target = target
        self.version = version
        self.headers = headers

    def values(self, name: str) -> list[str]:
        lowered = name.lower()
        return [value for key, value in self.headers if key.lower() == lowered]


def _safe_token(value: str) -> bool:
    return all(
        char == "\t" or 0x20 <= ord(char) <= 0x7E or ord(char) >= 0xA0
        for char in value
    )


def _header_line(name: str, value: str) -> bytes:
    if not name or not _safe_token(name) or not _safe_token(value):
        raise ValueError("unsafe HTTP header")
    return f"{name}: {value}\r\n".encode("latin-1")


async def _read_head(reader: asyncio.StreamReader) -> bytes:
    try:
        data = await asyncio.wait_for(
            reader.readuntil(b"\r\n\r\n"), timeout=HEADER_TIMEOUT
        )
    except asyncio.LimitOverrunError as exc:
        raise ValueError("HTTP headers are too large") from exc
    if len(data) > MAX_HEADER_BYTES:
        raise ValueError("HTTP headers are too large")
    return data


def _parse_head(data: bytes) -> tuple[int, str, list[tuple[str, str]]]:
    text = data[:-4].decode("latin-1")
    lines = text.split("\r\n")
    if not lines:
        raise ValueError("empty HTTP head")
    return 0, lines[0], [tuple(line.split(":", 1)) for line in lines[1:] if ":" in line]


def _parse_request(data: bytes) -> _Request:
    _, start, raw_headers = _parse_head(data)
    parts = start.split(" ")
    if len(parts) != 3:
        raise ValueError("bad HTTP request line")
    method, target, version = parts
    if version not in ("HTTP/1.1", "HTTP/1.0"):
        raise ValueError("unsupported HTTP version")
    headers = [(name.strip(), value.strip()) for name, value in raw_headers]
    return _Request(method, target, version, headers)


def _parse_status(data: bytes) -> tuple[int, str, list[tuple[str, str]]]:
    text = data[:-4].decode("latin-1")
    lines = text.split("\r\n")
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise ValueError("bad HTTP status line")
    headers = [(name.strip(), value.strip()) for line in lines[1:] if ":" in line for name, value in [line.split(":", 1)]]
    return int(parts[1]), lines[0], headers


def _target_path(target: str) -> tuple[str, str]:
    parts = urlsplit(target)
    path = parts.path or "/"
    if not path.startswith("/"):
        raise ValueError("unsupported HTTP request target")
    return path, parts.query


def _join_path(*parts: str) -> str:
    trailing = bool(parts) and parts[-1].endswith("/")
    base = "/" + "/".join(
        part.strip("/") for part in parts if part and part.strip("/")
    )
    if trailing and not base.endswith("/"):
        base += "/"
    return base or "/"


def _request_target(config: BridgeConfig, service: HttpService, target: str) -> str:
    path, query = _target_path(target)
    base = urlsplit(config.gateway_http_url).path
    joined = _join_path(base, service.prefix, path)
    return joined + (f"?{query}" if query else "")


def _is_websocket(request: _Request) -> bool:
    upgrade = ",".join(request.values("upgrade")).lower()
    connection = ",".join(request.values("connection")).lower()
    return "websocket" in upgrade and "upgrade" in connection


def _body_kind(request: _Request) -> tuple[str, int]:
    transfer = ",".join(request.values("transfer-encoding")).lower()
    lengths = request.values("content-length")
    if transfer:
        tokens = {token.strip() for token in transfer.split(",") if token.strip()}
        if tokens != {"chunked"}:
            raise ValueError("unsupported transfer-encoding")
        if lengths:
            raise ValueError("both transfer-encoding and content-length are set")
        return "chunked", 0
    if lengths:
        if len(set(lengths)) != 1 or not lengths[0].isdigit():
            raise ValueError("bad content-length")
        return "length", int(lengths[0])
    return "none", 0


def _upstream_headers(
    request: _Request,
    config: BridgeConfig,
    service: HttpService,
    token: str | None,
    *,
    websocket: bool,
) -> list[tuple[str, str]]:
    forwarded: list[tuple[str, str]] = []
    for name, value in request.headers:
        lowered = name.lower()
        if lowered in HOP_BY_HOP or lowered in {
            "host",
            "authorization",
            "expect",
            "upgrade",
            "forwarded",
        } or lowered.startswith("x-forwarded-"):
            continue
        if websocket and lowered not in SAFE_WS_HEADERS and lowered != "upgrade":
            # Keep only the handshake and ordinary end-to-end headers.
            if lowered.startswith("sec-websocket-"):
                pass
            elif lowered.startswith("x-") or lowered in {
                "accept",
                "accept-language",
                "content-type",
            }:
                pass
            else:
                continue
        if not _safe_token(value):
            raise ValueError("unsafe HTTP header value")
        forwarded.append((name, value))

    host = urlsplit(config.gateway_http_url).netloc
    forwarded.append(("Host", host))
    if token:
        forwarded.append(("Authorization", f"Bearer {token}"))
    forwarded.append(
        ("Connection", "Upgrade" if websocket else "close")
    )
    if websocket:
        forwarded.append(("Upgrade", "websocket"))
    return forwarded


async def _connect(config: BridgeConfig):
    parts = urlsplit(config.gateway_http_url)
    host = parts.hostname
    if not host:
        raise ValueError("GATEWAY_HTTP_URL has no host")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    context = ssl.create_default_context() if parts.scheme == "https" else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(
            host,
            port,
            ssl=context,
            server_hostname=host if context else None,
        ),
        timeout=CONNECT_TIMEOUT,
    )
    return reader, writer


async def _send_head(writer, start_line: str, headers) -> None:
    writer.write(start_line.encode("latin-1") + b"\r\n")
    for name, value in headers:
        writer.write(_header_line(name, value))
    writer.write(b"\r\n")
    await writer.drain()


async def _send_request_body(
    local_reader, upstream_writer, kind: str, length: int
) -> None:
    if kind == "none":
        return
    if kind == "length":
        remaining = length
        while remaining:
            data = await local_reader.read(min(STREAM_CHUNK, remaining))
            if not data:
                raise ValueError("client closed before the request body ended")
            upstream_writer.write(data)
            await upstream_writer.drain()
            remaining -= len(data)
        return

    while True:
        line = await local_reader.readuntil(b"\r\n")
        upstream_writer.write(line)
        size_text = line.split(b";", 1)[0].strip()
        try:
            size = int(size_text, 16)
        except ValueError as exc:
            raise ValueError("bad chunk size") from exc
        if size == 0:
            while True:
                trailer = await local_reader.readuntil(b"\r\n")
                upstream_writer.write(trailer)
                if trailer == b"\r\n":
                    break
            break
        data = await local_reader.readexactly(size + 2)
        upstream_writer.write(data)
        await upstream_writer.drain()


def _response_head(status_line: str, headers, *, websocket: bool) -> bytes:
    if websocket:
        return (
            status_line.encode("latin-1")
            + b"\r\n"
            + b"".join(_header_line(name, value) for name, value in headers)
            + b"\r\n"
        )
    filtered = [
        (name, value)
        for name, value in headers
        if name.lower() not in {"connection", "keep-alive"}
    ]
    return (
        status_line.encode("latin-1")
        + b"\r\n"
        + b"".join(_header_line(name, value) for name, value in filtered)
        + b"Connection: close\r\n\r\n"
    )


async def _relay_response_body(
    upstream_reader, local_writer, headers
) -> None:
    transfer = ",".join(
        value for name, value in headers if name.lower() == "transfer-encoding"
    ).lower()
    lengths = [value for name, value in headers if name.lower() == "content-length"]
    if "chunked" in transfer:
        while True:
            line = await upstream_reader.readuntil(b"\r\n")
            local_writer.write(line)
            size_text = line.split(b";", 1)[0].strip()
            size = int(size_text, 16)
            if size == 0:
                while True:
                    trailer = await upstream_reader.readuntil(b"\r\n")
                    local_writer.write(trailer)
                    if trailer == b"\r\n":
                        break
                break
            data = await upstream_reader.readexactly(size + 2)
            local_writer.write(data)
            await local_writer.drain()
        await local_writer.drain()
        return
    if lengths and lengths[0].isdigit():
        remaining = int(lengths[0])
        while remaining:
            data = await upstream_reader.read(min(STREAM_CHUNK, remaining))
            if not data:
                return
            local_writer.write(data)
            await local_writer.drain()
            remaining -= len(data)
        return
    while True:
        data = await upstream_reader.read(STREAM_CHUNK)
        if not data:
            return
        local_writer.write(data)
        await local_writer.drain()


async def _relay_websocket(
    local_reader, local_writer, upstream_reader, upstream_writer
) -> None:
    async def local_to_upstream():
        while True:
            data = await local_reader.read(STREAM_CHUNK)
            if not data:
                return
            upstream_writer.write(data)
            await upstream_writer.drain()

    async def upstream_to_local():
        while True:
            data = await upstream_reader.read(STREAM_CHUNK)
            if not data:
                return
            local_writer.write(data)
            await local_writer.drain()

    tasks = {
        asyncio.create_task(local_to_upstream()),
        asyncio.create_task(upstream_to_local()),
    }
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    for task in done:
        with contextlib.suppress(asyncio.CancelledError):
            task.result()


async def _proxy_http(
    local_reader,
    local_writer,
    request: _Request,
    config: BridgeConfig,
    service: HttpService,
    tokens: TokenProvider,
) -> None:
    path = _request_target(config, service, request.target)
    kind, length = _body_kind(request)
    if request.values("expect"):
        # The client is waiting for 100-continue; acknowledge before reading
        # the body. The Expect header is not forwarded.
        local_writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        await local_writer.drain()

    attempt = 0
    while True:
        token = await tokens.get(force=attempt == 1)
        upstream_reader, upstream_writer = await _connect(config)
        try:
            headers = _upstream_headers(
                request, config, service, token, websocket=False
            )
            await _send_head(
                upstream_writer,
                f"{request.method} {path} {request.version}",
                headers,
            )
            await _send_request_body(local_reader, upstream_writer, kind, length)
            response_head = await _read_head(upstream_reader)
            status, status_line, response_headers = _parse_status(response_head)
            if (
                status in (401, 403)
                and attempt == 0
                and kind == "none"
                and not config.allow_no_auth
            ):
                LOG.warning(
                    "gateway rejected the http token (%s) for %s; refreshing",
                    status,
                    service.name,
                )
                attempt = 1
                continue
            local_writer.write(
                _response_head(status_line, response_headers, websocket=False)
            )
            await local_writer.drain()
            await _relay_response_body(
                upstream_reader, local_writer, response_headers
            )
            LOG.info(
                "http %s %s -> %s (%s)",
                request.method,
                service.name,
                path.split("?", 1)[0],
                status,
            )
            return
        finally:
            upstream_writer.close()
            with contextlib.suppress(Exception):
                await upstream_writer.wait_closed()


async def _proxy_websocket(
    local_reader,
    local_writer,
    request: _Request,
    config: BridgeConfig,
    service: HttpService,
    tokens: TokenProvider,
) -> None:
    path = _request_target(config, service, request.target)
    attempt = 0
    while True:
        token = await tokens.get(force=attempt == 1)
        upstream_reader, upstream_writer = await _connect(config)
        try:
            headers = _upstream_headers(
                request, config, service, token, websocket=True
            )
            await _send_head(
                upstream_writer,
                f"GET {path} {request.version}",
                headers,
            )
            response_head = await _read_head(upstream_reader)
            status, status_line, response_headers = _parse_status(response_head)
            if (
                status in (401, 403)
                and attempt == 0
                and not config.allow_no_auth
            ):
                LOG.warning(
                    "gateway rejected the websocket token (%s) for %s; refreshing",
                    status,
                    service.name,
                )
                attempt = 1
                continue
            local_writer.write(
                _response_head(status_line, response_headers, websocket=status == 101)
            )
            await local_writer.drain()
            if status != 101:
                await _relay_response_body(
                    upstream_reader, local_writer, response_headers
                )
                LOG.info("ws %s -> %s (%s)", service.name, path.split("?", 1)[0], status)
                return
            LOG.info("ws %s open -> %s", service.name, path.split("?", 1)[0])
            await _relay_websocket(
                local_reader, local_writer, upstream_reader, upstream_writer
            )
            return
        finally:
            upstream_writer.close()
            with contextlib.suppress(Exception):
                await upstream_writer.wait_closed()


async def _send_error(writer, status: int, reason: str, message: str) -> None:
    body = message.encode("utf-8")
    writer.write(
        f"HTTP/1.1 {status} {reason}\r\n".encode("latin-1")
        + b"Content-Type: text/plain; charset=utf-8\r\n"
        + f"Content-Length: {len(body)}\r\n".encode("latin-1")
        + b"Connection: close\r\n\r\n"
        + body
    )
    await writer.drain()


async def handle_http_connection(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    config: BridgeConfig,
    service: HttpService,
    tokens: TokenProvider,
) -> None:
    """Serve one local connection for a configured HTTP/WS route."""

    peer = writer.get_extra_info("peername")
    try:
        head = await _read_head(reader)
        request = _parse_request(head)
        if request.method.upper() == "CONNECT":
            await _send_error(writer, 405, "Method Not Allowed", "CONNECT is not supported")
            return
        if _is_websocket(request):
            await _proxy_websocket(
                reader, writer, request, config, service, tokens
            )
        else:
            await _proxy_http(reader, writer, request, config, service, tokens)
    except asyncio.TimeoutError:
        with contextlib.suppress(Exception):
            await _send_error(writer, 504, "Gateway Timeout", "upstream timed out")
    except asyncio.IncompleteReadError:
        with contextlib.suppress(Exception):
            await _send_error(writer, 400, "Bad Request", "incomplete request")
    except ValueError as exc:
        with contextlib.suppress(Exception):
            await _send_error(writer, 400, "Bad Request", str(exc))
    except RuntimeError as exc:
        LOG.warning("http proxy %s token error: %s", service.name, exc)
        with contextlib.suppress(Exception):
            await _send_error(writer, 502, "Bad Gateway", "token unavailable")
    except (OSError, ssl.SSLError) as exc:
        LOG.warning("http proxy %s failed: %s", service.name, type(exc).__name__)
        with contextlib.suppress(Exception):
            await _send_error(writer, 502, "Bad Gateway", "upstream connection failed")
    except Exception:  # noqa: BLE001
        LOG.exception("http proxy %s failed", service.name)
        with contextlib.suppress(Exception):
            await _send_error(writer, 500, "Internal Server Error", "proxy error")
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        LOG.debug("http proxy close %s local=%s", service.name, peer)
