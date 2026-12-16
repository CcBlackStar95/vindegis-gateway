"""Local TCP-to-WebSocket tunnel bridge.

One WebSocket is opened per accepted local TCP connection. The bridge obtains an
access token with the Keycloak loopback PKCE, device-code, password or
refresh-token grant, refreshes it shortly before expiry, and retries once after a
401/403 handshake. Tokens are never logged.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import json
import logging
import os
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Mapping

from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from .config import (
    DEFAULT_CALLBACK_TIMEOUT,
    DEFAULT_REDIRECT_URI,
    BridgeConfig,
    HttpService,
)
from .http_proxy import handle_http_connection

LOG = logging.getLogger("client-bridge")
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class TokenEndpointError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _safe_detail(value: str, limit: int = 200) -> str:
    return "".join(char for char in value if char.isprintable())[:limit]


def _post_form(url: str, fields: Mapping[str, str], user_agent: str = "") -> dict:
    body = urllib.parse.urlencode(fields).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    if user_agent:
        headers["User-Agent"] = user_agent
    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        payload = {}
        with contextlib.suppress(Exception):
            payload = json.loads(exc.read())
        code = _safe_detail(str(payload.get("error") or ""))
        description = _safe_detail(str(payload.get("error_description") or ""))
        detail = f"{code}: {description}" if code and description else (code or description)
        if not code and exc.code in (401, 403):
            detail = (
                "the authorization server rejected the request; if this is an "
                "edge/WAF page, set USER_AGENT to a value the edge allows; "
                "otherwise check that the client enables the device grant"
            )
        raise TokenEndpointError(
            code,
            f"authorization server returned {exc.code}"
            + (f" ({detail})" if detail else ""),
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"cannot reach the authorization server: {exc}")


def _device_token(config: BridgeConfig) -> dict:
    """Complete the OAuth 2.0 device authorization grant."""
    verifier, challenge = _pkce_pair()
    try:
        authorization = _post_form(
            config.device_authorization_endpoint,
            {
                "client_id": config.client_id,
                "scope": "openid",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
            config.user_agent,
        )
    except TokenEndpointError as exc:
        raise RuntimeError(f"device authorization failed: {exc}") from exc
    device_code = authorization.get("device_code")
    if not device_code:
        raise RuntimeError("device authorization response has no device_code")
    interval = max(int(authorization.get("interval") or 5), 1)
    deadline = time.monotonic() + float(authorization.get("expires_in") or 600)
    prompt = authorization.get("verification_uri_complete") or authorization.get(
        "verification_uri"
    )
    LOG.warning(
        "authorize this client at %s and enter code %s",
        prompt,
        authorization.get("user_code", ""),
    )
    while True:
        if time.monotonic() >= deadline:
            raise RuntimeError("device authorization expired")
        time.sleep(interval)
        try:
            return _post_form(
                config.token_endpoint,
                {
                    "grant_type": DEVICE_GRANT,
                    "device_code": device_code,
                    "client_id": config.client_id,
                    "code_verifier": verifier,
                    **(
                        {"client_secret": config.client_secret}
                        if config.client_secret
                        else {}
                    ),
                },
                config.user_agent,
            )
        except TokenEndpointError as exc:
            if exc.code == "authorization_pending":
                continue
            if exc.code == "slow_down":
                interval += 5
                continue
            if exc.code == "expired_token":
                raise RuntimeError("device authorization expired") from exc
            if exc.code == "access_denied":
                raise RuntimeError("device authorization denied") from exc
            raise


class _CallbackHandler(BaseHTTPRequestHandler):
    """One-shot loopback redirect handler for the authorization-code flow."""

    server: "_CallbackServer"

    timeout = 10

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != self.server.callback_path:
            self._respond(404, "Not found")
            return
        params = urllib.parse.parse_qs(parsed.query)
        self.server.result = {
            "code": params.get("code", [""])[0],
            "state": params.get("state", [""])[0],
            "error": params.get("error", [""])[0],
            "detail": params.get("error_description", [""])[0],
        }
        if self.server.result["error"] or not self.server.result["code"]:
            self._respond(400, "Authorization failed. You can close this window.")
        else:
            self._respond(200, "Authorization complete. You can close this window.")
        self.server.done.set()

    def _respond(self, status: int, message: str) -> None:
        body = (
            "<!doctype html><html><head><meta charset=\"utf-8\">"
            "<title>Vindegis client</title></head><body>"
            f"<p>{html.escape(message)}</p></body></html>"
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class _CallbackServer(HTTPServer):
    """Loopback HTTP server with the callback result shared with the caller."""

    allow_reuse_address = True

    def __init__(self, address, callback_path: str):
        super().__init__(address, _CallbackHandler)
        self.callback_path = callback_path
        self.result: dict | None = None
        self.done = threading.Event()


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _authorization_url(config: BridgeConfig, state: str, challenge: str) -> str:
    fields = {
        "client_id": config.client_id,
        "response_type": "code",
        "redirect_uri": config.redirect_uri,
        "scope": "openid",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    separator = "&" if "?" in config.authorization_endpoint else "?"
    return config.authorization_endpoint + separator + urllib.parse.urlencode(fields)


def _open_browser(url: str) -> bool:
    try:
        return bool(webbrowser.open(url, new=1, autoraise=True))
    except (OSError, webbrowser.Error):
        return False


def _loopback_token(config: BridgeConfig) -> dict:
    """Complete an authorization-code + PKCE flow through a loopback callback."""
    parsed = urllib.parse.urlsplit(config.redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if not port:
        raise RuntimeError("OAuth redirect URI has no port")
    try:
        server = _CallbackServer((host, port), parsed.path)
    except OSError as exc:
        raise RuntimeError(
            f"cannot bind OAuth callback on {host}:{port}: {exc}"
        ) from exc

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    url = _authorization_url(config, state, challenge)
    LOG.warning("open this URL to sign in with Keycloak (MFA supported): %s", url)
    if not _open_browser(url):
        LOG.warning("browser did not open; open the URL above manually")

    try:
        if not server.done.wait(config.callback_timeout):
            raise RuntimeError("OAuth callback timed out")
        result = server.result or {}
        if result.get("error"):
            detail = result.get("detail") or result["error"]
            raise RuntimeError(f"authorization failed: {detail}")
        if not secrets.compare_digest(str(result.get("state") or ""), state):
            raise RuntimeError("OAuth state mismatch")
        code = str(result.get("code") or "")
        if not code:
            raise RuntimeError("OAuth callback returned no code")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    return _post_form(
        config.token_endpoint,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.redirect_uri,
            "client_id": config.client_id,
            "code_verifier": verifier,
            **(
                {"client_secret": config.client_secret}
                if config.client_secret
                else {}
            ),
        },
        config.user_agent,
    )


def _lifetime(payload: dict) -> float:
    expires_in = payload.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        return float(expires_in)
    token = payload.get("access_token", "")
    with contextlib.suppress(Exception):
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if isinstance(claims.get("exp"), (int, float)):
            return max(float(claims["exp"]) - time.time(), 5.0)
    return 60.0


class TokenManager:
    """Fetch and refresh the access token for one bridge configuration."""

    def __init__(self, config: BridgeConfig):
        self.config = config
        self.access: str | None = None
        self.refresh_file = config.refresh_token_file or None
        self.refresh: str | None = self._load_refresh() or config.refresh_token or None
        self.refresh_at = 0.0
        self.lock = asyncio.Lock()
        if config.allow_password_grant and config.username and config.password:
            LOG.warning(
                "ALLOW_PASSWORD_GRANT=1 uses the password grant, which bypasses "
                "MFA; prefer USE_LOOPBACK_PKCE=1 or USE_DEVICE_CODE=1"
            )

    def _load_refresh(self) -> str | None:
        if not self.refresh_file:
            return None
        try:
            with open(self.refresh_file, encoding="utf-8") as handle:
                token = handle.read().strip()
        except FileNotFoundError:
            return None
        except OSError as exc:
            LOG.warning("cannot read REFRESH_TOKEN_FILE: %s", exc)
            return None
        return token or None

    def _persist_refresh(self, token: str) -> None:
        """Atomically persist a rotated refresh token with owner-only mode."""
        if not self.refresh_file:
            return
        directory = os.path.dirname(os.path.abspath(self.refresh_file)) or "."
        try:
            fd, temp_path = tempfile.mkstemp(prefix=".refresh-", dir=directory)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(token)
                with contextlib.suppress(OSError):
                    os.chmod(temp_path, 0o600)
                os.replace(temp_path, self.refresh_file)
            finally:
                with contextlib.suppress(OSError):
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
        except OSError as exc:
            LOG.warning("cannot persist rotated refresh token: %s", exc)

    def _store(self, payload: dict) -> None:
        if not payload.get("access_token"):
            raise RuntimeError("token endpoint response has no access_token")
        self.access = payload["access_token"]
        rotated = payload.get("refresh_token")
        if rotated:
            self.refresh = rotated
            if self.refresh_file:
                self._persist_refresh(rotated)
            else:
                LOG.warning(
                    "refresh token rotated but REFRESH_TOKEN_FILE is unset; "
                    "the next refresh may fail"
                )
        lifetime = _lifetime(payload)
        self.refresh_at = time.monotonic() + max(
            lifetime - self.config.token_refresh_margin, 5.0
        )
        LOG.info("access token refreshed (valid about %ds)", int(lifetime))

    async def get(self, force: bool = False) -> str | None:
        if self.config.allow_no_auth:
            return None
        async with self.lock:
            if not force and self.access and time.monotonic() < self.refresh_at:
                return self.access
            if self.refresh:
                try:
                    payload = await asyncio.to_thread(
                        _post_form,
                        self.config.token_endpoint,
                        {
                            "grant_type": "refresh_token",
                            "refresh_token": self.refresh,
                            "client_id": self.config.client_id,
                            **(
                                {"client_secret": self.config.client_secret}
                                if self.config.client_secret
                                else {}
                            ),
                        },
                        self.config.user_agent,
                    )
                    self._store(payload)
                    return self.access
                except RuntimeError as exc:
                    fallback = (
                        self.config.use_loopback_pkce
                        or self.config.use_device_code
                        or bool(
                            self.config.allow_password_grant
                            and self.config.username
                            and self.config.password
                        )
                    )
                    if not fallback:
                        raise RuntimeError(
                            "refresh failed and no interactive or password "
                            f"authentication is configured: {exc}"
                        )
                    LOG.warning(
                        "refresh failed (%s); falling back to %s",
                        exc,
                        "loopback PKCE"
                        if self.config.use_loopback_pkce
                        else "device code"
                        if self.config.use_device_code
                        else "the password grant",
                    )
            if self.config.use_loopback_pkce:
                payload = await asyncio.to_thread(_loopback_token, self.config)
            elif self.config.use_device_code:
                payload = await asyncio.to_thread(_device_token, self.config)
            elif (
                self.config.allow_password_grant
                and self.config.username
                and self.config.password
            ):
                payload = await asyncio.to_thread(
                    _post_form,
                    self.config.token_endpoint,
                    {
                        "grant_type": "password",
                        "username": self.config.username,
                        "password": self.config.password,
                        "client_id": self.config.client_id,
                        "scope": "openid",
                        **(
                            {"client_secret": self.config.client_secret}
                            if self.config.client_secret
                            else {}
                        ),
                    },
                    self.config.user_agent,
                )
            else:
                raise RuntimeError(
                    "no refresh token, password, loopback PKCE, or device code configured"
                )
            self._store(payload)
            return self.access


class TunnelServer:
    """TCP listeners that relay each connection to a gateway WebSocket."""

    def __init__(self, config: BridgeConfig):
        self.config = config
        self.tokens = TokenManager(config)
        self._servers: list[asyncio.AbstractServer] = []
        self._serve_tasks: set[asyncio.Task] = set()
        self._closed = asyncio.Event()

    async def __aenter__(self) -> "TunnelServer":
        return await self.start()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def start(self) -> "TunnelServer":
        """Obtain a token (unless disabled), bind the listeners, return self."""

        if self.config.allow_no_auth:
            LOG.warning(
                "ALLOW_NO_AUTH is set: tunnels open WITHOUT a token; "
                "only valid when the gateway runs with NO_AUTH=true"
            )
        else:
            await self.tokens.get()
        try:
            for service, port in sorted(self.config.services.items()):
                server = await asyncio.start_server(
                    self._handler_for(service), self.config.bind, port
                )
                self._servers.append(server)
                self._serve_tasks.add(asyncio.create_task(server.serve_forever()))
                LOG.info(
                    "listening %s:%s -> %s/%s",
                    self.config.bind,
                    port,
                    self.config.gateway_ws_url,
                    service,
                )
            for http_service in sorted(
                self.config.http_services.values(), key=lambda item: item.name
            ):
                server = await asyncio.start_server(
                    self._http_handler_for(http_service),
                    self.config.bind,
                    http_service.port,
                )
                self._servers.append(server)
                self._serve_tasks.add(asyncio.create_task(server.serve_forever()))
                LOG.info(
                    "listening %s:%s -> %s%s",
                    self.config.bind,
                    http_service.port,
                    self.config.gateway_http_url.rstrip("/"),
                    http_service.prefix,
                )
        except BaseException:
            await self.close()
            raise
        return self

    async def wait_closed(self) -> None:
        """Wait until :meth:`close` has run."""

        await self._closed.wait()

    async def close(self) -> None:
        """Close every listener and unblock :meth:`wait_closed`."""

        servers = self._servers
        self._servers = []
        for server in servers:
            server.close()
        if servers:
            await asyncio.gather(
                *(server.wait_closed() for server in servers), return_exceptions=True
            )
        tasks = list(self._serve_tasks)
        self._serve_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._closed.set()

    async def _open_ws(self, service: str):
        for attempt in (0, 1):
            token = await self.tokens.get(force=attempt == 1)
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            try:
                return await ws_connect(
                    f"{self.config.gateway_ws_url}/{service}",
                    additional_headers=headers,
                    max_size=self.config.max_frame_bytes,
                    compression=None,
                    open_timeout=15,
                    ping_interval=20,
                )
            except InvalidStatus as exc:
                status = exc.response.status_code
                if (
                    status in (401, 403)
                    and attempt == 0
                    and not self.config.allow_no_auth
                ):
                    LOG.warning("gateway rejected the token (%s); refreshing", status)
                    continue
                LOG.error(
                    "gateway refused the websocket for %s (%s)", service, status
                )
                return None
            except (OSError, ConnectionClosed) as exc:
                LOG.error("cannot open websocket for %s: %s", service, exc)
                return None
        return None

    async def _relay(self, reader, writer, ws) -> None:
        async def tcp_to_ws():
            while True:
                data = await reader.read(65536)
                if not data:
                    return
                await ws.send(data)

        async def ws_to_tcp():
            async for message in ws:
                if isinstance(message, str):
                    raise ValueError("text frames are not supported")
                writer.write(message)
                await writer.drain()

        tasks = {asyncio.create_task(tcp_to_ws()), asyncio.create_task(ws_to_tcp())}
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            exc = task.exception()
            if exc and not isinstance(exc, (ConnectionClosed, ValueError)):
                LOG.debug("relay ended: %s", exc)

    def _http_handler_for(self, service: HttpService):
        async def handle(reader, writer):
            try:
                await handle_http_connection(
                    reader, writer, self.config, service, self.tokens
                )
            except Exception:  # noqa: BLE001
                LOG.exception("http proxy crashed for %s", service.name)
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()

        return handle

    def _handler_for(self, service: str):
        async def handle(reader, writer):
            peer = writer.get_extra_info("peername")
            try:
                ws = await self._open_ws(service)
            except RuntimeError as exc:
                LOG.error("cannot obtain a token for %s: %s", service, exc)
                ws = None
            if ws is None:
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()
                return
            LOG.info(
                "open %s local=%s remote=%s", service, peer, ws.remote_address
            )
            try:
                await self._relay(reader, writer, ws)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("bridge error for %s: %s", service, exc)
            finally:
                if ws.close_code is not None:
                    LOG.info(
                        "websocket closed %s code=%s reason=%r",
                        service,
                        ws.close_code,
                        ws.close_reason or "",
                    )
                with contextlib.suppress(Exception):
                    await ws.close()
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()
                LOG.info("close %s local=%s", service, peer)

        return handle


def start_tunnel(
    *,
    gateway_ws_url: str,
    services: Mapping[str, int] | None = None,
    gateway_http_url: str = "",
    http_services: Mapping[str, HttpService] | None = None,
    token_endpoint: str = "",
    client_id: str = "",
    client_secret: str = "",
    username: str = "",
    password: str = "",
    device_authorization_endpoint: str = "",
    authorization_endpoint: str = "",
    use_device_code: bool = False,
    use_loopback_pkce: bool = False,
    allow_password_grant: bool = False,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    callback_timeout: int = DEFAULT_CALLBACK_TIMEOUT,
    refresh_token: str = "",
    refresh_token_file: str = "",
    bind: str = "127.0.0.1",
    allow_non_loopback_bind: bool = False,
    token_refresh_margin: int = 60,
    allow_no_auth: bool = False,
    log_level: str = "INFO",
) -> TunnelServer:
    """Build a :class:`TunnelServer` from keyword arguments.

    Use it as an async context manager::

        async with start_tunnel(gateway_ws_url=..., services=...) as tunnel:
            await tunnel.wait_closed()
    """

    if services is None:
        services = {} if http_services else {"mongo": 27017}
    config = BridgeConfig(
        gateway_ws_url=gateway_ws_url,
        services=services,
        gateway_http_url=gateway_http_url,
        http_services=http_services or {},
        token_endpoint=token_endpoint,
        client_id=client_id,
        client_secret=client_secret,
        username=username,
        password=password,
        device_authorization_endpoint=device_authorization_endpoint,
        authorization_endpoint=authorization_endpoint,
        use_device_code=use_device_code,
        use_loopback_pkce=use_loopback_pkce,
        allow_password_grant=allow_password_grant,
        redirect_uri=redirect_uri,
        callback_timeout=callback_timeout,
        refresh_token=refresh_token,
        refresh_token_file=refresh_token_file,
        bind=bind,
        allow_non_loopback_bind=allow_non_loopback_bind,
        token_refresh_margin=token_refresh_margin,
        allow_no_auth=allow_no_auth,
        log_level=log_level,
    )
    return TunnelServer(config)
