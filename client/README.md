# Vindegis client bridge

`vindegis-client` runs on the developer machine and exposes local ports. Each
port is configured with a transport:

* an **HTTP/WS** port forwards to a gateway HTTP route over HTTPS and injects the
  user's Keycloak bearer token, so an HTTP client can use `127.0.0.1:<port>`
  without auth code;
* a **TCP** port opens one WebSocket per accepted connection to the gateway
  tunnel, so MongoDB clients (mongosh, Motor, Compass, ...) connect as if the
  database were local.

The local port is only a listener. The panel-generated compose file sets the
transport from each endpoint kind: `9200` can be HTTPS and `9201` WSS for the
same service.

The package installs the `vindegis-client` console script (also
`python -m vindegis_client`) and `start_tunnel()`, `TunnelServer` and
`BridgeConfig` for application code.

## Install

From this directory:

```bash
python -m pip install .
```

or from a built wheel:

```bash
python -m build .
python -m pip install dist/vindegis_client-0.1.0-py3-none-any.whl
```

Requires Python 3.10+ and `websockets>=17.4,<18`.

## CLI

Configuration comes from the environment; there are no flags besides `--help`
and `--version`.

```bash
export GATEWAY_WS_URL=wss://gateway.example.com/tunnel
export TUNNEL_SERVICES=mongo=27017
export KEYCLOAK_TOKEN_URL=https://keycloak.example.com/realms/dev/protocol/openid-connect/token
export KEYCLOAK_CLIENT_ID=vindegis-cli
export USE_LOOPBACK_PKCE=1

vindegis-client
```

For an HTTP route instead of a tunnel:

```bash
export GATEWAY_WS_URL=wss://gateway.example.com/tunnel
export GATEWAY_HTTP_URL=https://gateway.example.com/proxy-gateway
export HTTP_SERVICES=elasticsearch=9200=/elasticsearch
export TUNNEL_SERVICES=
export KEYCLOAK_TOKEN_URL=https://keycloak.example.com/realms/dev/protocol/openid-connect/token
export KEYCLOAK_CLIENT_ID=vindegis-cli
export USE_DEVICE_CODE=1

vindegis-client
```

Then point the client at `http://127.0.0.1:9200`; the bridge forwards to
`https://gateway.example.com/proxy-gateway/elasticsearch` with the bearer token.
Set `TUNNEL_SERVICES=` explicitly for an HTTP-only setup. `mongosh --port 27017`
(or a Motor URI) then works for the TCP example. Use
`python -m vindegis_client` if the script is not on `PATH`.

## Python API

```python
import asyncio
from vindegis_client import start_tunnel

async def main():
    async with start_tunnel(
        gateway_ws_url="wss://gateway.example.com/tunnel",
        services={"mongo": 27017},
        token_endpoint="https://keycloak.example.com/realms/dev/protocol/openid-connect/token",
        client_id="vindegis-cli",
        use_loopback_pkce=True,
    ) as tunnel:
        await tunnel.wait_closed()

asyncio.run(main())
```

`start_tunnel()` returns a `TunnelServer`. `async with` calls `start()` and
`close()`; `wait_closed()` waits for `close()`. Safe defaults are bind
`127.0.0.1`, `services={"mongo": 27017}`, refresh margin 60 seconds and
`allow_no_auth=False`. `BridgeConfig.from_env()` (the CLI path) also defaults
`LOCAL_BIND` to `127.0.0.1`; container templates set `0.0.0.0` explicitly so the
loopback publish works.

## Configuration

| variable | meaning |
|---|---|
| `GATEWAY_WS_URL` | tunnel base URL, e.g. `wss://gateway/tunnel`; `ws://` requires `ALLOW_INSECURE_TRANSPORT=1` or `ALLOW_NO_AUTH` |
| `TUNNEL_SERVICES` | `service=local_port` pairs for TCP tunnels (default `mongo=27017`; set empty when using only HTTP) |
| `GATEWAY_HTTP_URL` | public HTTP base for non-tunnel routes, e.g. `https://gateway/proxy-gateway`; required with `HTTP_SERVICES` |
| `HTTP_SERVICES` | `service=local_port=/prefix` entries for HTTPS/WS routes; the client injects the bearer and only forwards to `GATEWAY_HTTP_URL + prefix` |
| `KEYCLOAK_TOKEN_URL` | full token endpoint; `https://` is required with auth |
| `KEYCLOAK_CLIENT_ID` | client with the selected flows enabled |
| `KEYCLOAK_CLIENT_SECRET` | optional, only for confidential clients |
| `KEYCLOAK_AUTH_URL` | optional authorization endpoint; derived from `KEYCLOAK_TOKEN_URL` by replacing `/token` with `/auth` |
| `KEYCLOAK_DEVICE_URL` | optional device endpoint; derived by replacing `/token` with `/auth/device` |
| `USE_LOOPBACK_PKCE` | `1` to open the system browser for an authorization-code + PKCE flow (desktop MFA) |
| `OAUTH_REDIRECT_URI` | loopback callback registered in Keycloak; default `http://127.0.0.1:8765/callback` |
| `OAUTH_CALLBACK_TIMEOUT` | seconds to wait for the browser callback; default `300` |
| `USE_DEVICE_CODE` | `1` to use the device flow (headless/container MFA) |
| `USERNAME`, `PASSWORD` | password-grant credentials; requires `ALLOW_PASSWORD_GRANT=1` |
| `ALLOW_PASSWORD_GRANT` | `1` to enable the password grant; it bypasses MFA |
| `REFRESH_TOKEN` | optional; tried before interactive or password login |
| `REFRESH_TOKEN_FILE` | persist rotated refresh tokens atomically (mode 0600); without it a rotation warning is logged and the next refresh may fail |
| `LOCAL_BIND` | listener address; default `127.0.0.1` |
| `ALLOW_NON_LOOPBACK_BIND` | `1` to allow a non-loopback `LOCAL_BIND`; required for the container's internal `0.0.0.0` bind |
| `TOKEN_REFRESH_MARGIN` | seconds before expiry to refresh (default 60) |
| `MAX_FRAME_BYTES` | largest accepted WebSocket message (default 64 MiB, 1-256 MiB) |
| `USER_AGENT` | User-Agent for the Keycloak token/device endpoint when an edge/WAF rejects the default |
| `ALLOW_NO_AUTH` | **dev only**: open tunnels without a bearer token (gateway must run `NO_AUTH=true`) |
| `ALLOW_INSECURE_TRANSPORT` | **trusted local test only**: allow `ws://`/`http://` with auth enabled |
| `LOG_LEVEL` | Python logging level (default `INFO`) |

With authentication enabled, `GATEWAY_WS_URL` must be `wss://`,
`KEYCLOAK_TOKEN_URL`/`KEYCLOAK_AUTH_URL` must be `https://`, and
`GATEWAY_HTTP_URL` must be `https://` when `HTTP_SERVICES` is set. A trusted local
test can opt out with `ALLOW_INSECURE_TRANSPORT=1`.

The Keycloak user needs the tunnel route's roles (`db-tunnel` plus the
per-service role). The client must enable the selected flow and, for loopback
PKCE, register the callback URI as a valid redirect on a public client.

For a multiport application, use one explicit name per server-side port or
surface and one local port each. There are no ranges or wildcards:

```bash
export TUNNEL_SERVICES=mongo=27017,redis=6379
```

Here `mongo` and `redis` are server-side tunnel names (for example
`mongo=mongodb:27017`) and `27017`/`6379` are local listeners. The MinIO console
is not a tunnel service: it is served through the gateway. The MinIO S3 API also
goes through the gateway `/assets` route. See
[`../docs/ACCESS_POLICY.md`](../docs/ACCESS_POLICY.md).

## Login flows

**Loopback PKCE (desktop).** Set `USE_LOOPBACK_PKCE=1` and leave
`USERNAME`/`PASSWORD` unset. The client opens the system browser at Keycloak,
which performs password and TOTP/WebAuthn, then redirects to the local callback.
The client exchanges the code with its PKCE verifier. The default callback is
`http://127.0.0.1:8765/callback`; change it with `OAUTH_REDIRECT_URI` and
register the exact URI. The client refuses non-loopback callback hosts and waits
`OAUTH_CALLBACK_TIMEOUT` seconds. If the browser cannot open, it prints the
authorization URL.

**Device code (headless/container).** Set `USE_DEVICE_CODE=1` and leave
`USERNAME`/`PASSWORD` unset. The client prints the verification URL and user code,
waits for approval, and sends S256 PKCE. Use this when no browser can reach the
client's loopback listener, such as the Docker container.

**Password grant.** Opt in with `ALLOW_PASSWORD_GRANT=1` only for a non-MFA
legacy realm; it bypasses MFA.

Set `REFRESH_TOKEN_FILE` to persist a rotated refresh token. Later starts reuse it
without another login until Keycloak expires it or the session is revoked. The
standalone bootstrap enables Standard Flow + S256 PKCE and device code on the CLI
client; Direct Access Grant is disabled by default.

## HTTP proxy behaviour

The HTTP proxy is not an open forward proxy. It accepts `CONNECT` only to reject
it, always connects to `GATEWAY_HTTP_URL`, replaces the client `Host` and
`Authorization`, and never follows redirects. `HTTP_SERVICES` prefixes must start
with `/` and must not contain `..`, `?`, `#`, whitespace or `=`.

## Docker

```bash
docker build -t vindegis-client client/

docker run --rm \
  -p 127.0.0.1:27017:27017 \
  -e GATEWAY_WS_URL=wss://gateway.example.com/tunnel \
  -e TUNNEL_SERVICES=mongo=27017 \
  -e KEYCLOAK_TOKEN_URL=https://keycloak.example.com/realms/dev/protocol/openid-connect/token \
  -e KEYCLOAK_CLIENT_ID=vindegis-cli \
  -e USE_DEVICE_CODE=1 \
  vindegis-client
```

The image installs the local package, runs as `nobody`, and listens on `0.0.0.0`
inside the container so the loopback publish works. A browser callback to the
host cannot reach the container, so use device code in the container and loopback
PKCE on the desktop.

## Behaviour

* One WebSocket per local TCP connection with a fresh access token. Each
  handshake sends `Authorization: Bearer <token>`; the gateway validates it
  before opening the tunnel. The token manager refreshes before expiry, and a
  401/403 on the handshake forces one refresh and one retry.
* When the WebSocket ends (30 min maximum age, network error, gateway restart)
  the local socket is closed so the driver reconnects; in-flight operations may
  fail and must be retried.
* Text frames are rejected; MongoDB's binary framing is relayed unchanged.
* The refresh token returned by Keycloak replaces the configured one for the
  process lifetime.
* TLS uses the system trust store; point `SSL_CERT_FILE` at a CA bundle for a
  private CA.

## Security

* The listener defaults to loopback. Publish only on loopback
  (`-p 127.0.0.1:27017:27017`); the container listens on `0.0.0.0` only so that
  mapping works.
* With auth enabled the bridge requires `wss://` and `https://` and refuses to
  send a token or password in cleartext unless `ALLOW_INSECURE_TRANSPORT=1` is
  set for a trusted local test.
* Ports must be above 1024 (the image runs as `nobody`).
* Credentials come from the environment and are visible to `docker inspect` and
  the process list. Use a restrictive `--env-file` or a Docker secret mount; no
  credential or token is logged.
* Prefer a dedicated Keycloak client and user per developer. Loopback PKCE and
  device code keep the user's identity; a client-credentials token cannot tell
  users apart.
* `ALLOW_NO_AUTH` is development-only and valid only when the gateway runs with
  `NO_AUTH=true`. The target service does not authenticate the tunnel; the
  gateway validates the handshake.

## Local development and Compose

### Local test without Keycloak

`tests/mock_oidc.py` serves `/token` for the fixtures, so the bridge can run
against the dev stack (`dev/docker-compose.yml`, `NO_AUTH=true`):

```bash
docker run -d --name dev-oidc --network vindegis-dev_default \
  --network-alias oidc -v "$PWD/tests:/tests:ro" python:3.13-alpine \
  python /tests/mock_oidc.py

docker run -d --name dev-client --network vindegis-dev_default \
  -p 127.0.0.1:27017:27017 \
  -e GATEWAY_WS_URL=ws://gateway:8080/tunnel \
  -e TUNNEL_SERVICES=mongo=27017 \
  -e KEYCLOAK_TOKEN_URL=http://oidc:8080/token \
  -e KEYCLOAK_CLIENT_ID=gateway \
  -e USERNAME=alice -e PASSWORD=test \
  -e ALLOW_INSECURE_TRANSPORT=1 \
  vindegis-client
```

A MongoDB client on `127.0.0.1:27017` then reaches `mongodb:27017`.

### MongoDB Compass with the dev stack

Use the ready-made override (`ALLOW_NO_AUTH`, port **27030**):

```bash
docker compose -f dev/docker-compose.yml -f dev/docker-compose.client.yml up -d --build
```

Compass: host `127.0.0.1`, port `27030`, no authentication, Direct Connection.

### Tests

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

The client tests are separate from the root gateway suite.

## Versioning and releases

Use the same release line for gateway, tunnel and client; the matrix and contract
are in [`docs/COMPATIBILITY.md`](../docs/COMPATIBILITY.md). Install from source
(`python -m pip install .`) or build a local wheel with `python -m build .`.

The package version lives in `vindegis_client.__version__` and is read by
`pyproject.toml` at build time. A `client-v<version>` tag (for example
`client-v0.1.0`) feeds the `release-client` workflow, which uploads
`client/dist/*` as a workflow artefact (no PyPI publish). Record user-visible
changes in `CHANGELOG.md`; keep any tag version equal to `__version__`.
