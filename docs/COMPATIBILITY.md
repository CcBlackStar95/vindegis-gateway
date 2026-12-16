# Component compatibility

This page is the version matrix and the cross-component contract. The admin panel
(`webapp/`) is optional and is not a runtime dependency. Environment variables,
route fields, S3 behaviour and panel management are documented once in
[`CONFIGURATION.md`](CONFIGURATION.md), [`../tunnel/README.md`](../tunnel/README.md),
[`../client/README.md`](../client/README.md) and [`../webapp/README.md`](../webapp/README.md).
Deployment templates are in [`../deploy/standalone/README.md`](../deploy/standalone/README.md).

## Release line

The current release line is **0.1.0**, recorded in the root [`VERSION`](../VERSION)
and used as the default image label.

| Component | Version source | Verification |
|---|---|---|
| Gateway image | `ARG VERSION=0.1.0` in `Dockerfile`, exposed as an OCI label | `docker inspect` label |
| Tunnel image | `ARG VERSION=0.1.0` in `tunnel/Dockerfile`, exposed as an OCI label | `docker inspect` label |
| Client package | `vindegis_client.__version__ = "0.1.0"` | `vindegis-client --version` |

Images use `org.opencontainers.image.title` (`Vindegis gateway`,
`Vindegis tunnel`, `Vindegis client`) and `org.opencontainers.image.version`.
A build can override the label with `--build-arg VERSION=...`. Tagged image
releases, checksums and a tested mixed-version matrix are not provided.

## Runtime and pinned versions

| Component | Runtime | Pinned dependency versions |
|---|---|---|
| Gateway | **OpenResty 1.31.9.1** (nginx core 1.31.9), digest-pinned `openresty/openresty:alpine` base | `lua-resty-openidc` 1.9.3 and `lua-resty-session` 4.2.0 (upstream tags + sha256); `lua-resty-openssl` 1.8.0, `lua-resty-string` 0.11, `lua-resty-hmac` 0.06, `lua-resty-jwt` 0.3.2, `lua-resty-http` 0.17.1, `lua-ffi-zlib` 0.6.0 (see [`dependencies.lock`](../dependencies.lock)) |
| Tunnel | Python 3.13 (`python:3.13-alpine`) | `websockets==17.4` (`tunnel/requirements.txt`) |
| Client | Python **3.10+**; image is Python 3.13 | `websockets==17.4` in the image; package requires `websockets>=17.4,<18` |
| Dev backing services | Elasticsearch **8.18.8** (security off), Keycloak **26.4**, MongoDB 7.0, archived MinIO 2025.5 (`bitnamilegacy`) | `docker compose -f dev/docker-compose.yml config`; [`../dev/README.md`](../dev/README.md) |

A direct OpenResty install is not a released artefact. It must provide the same
Lua modules at compatible versions, the same nginx features, and the generated
include files normally written by `entrypoint.sh`; see
[`../deploy/standalone/README.md#direct-openresty`](../deploy/standalone/README.md#direct-openresty).

## Environment contract

The full variable tables live in the component references; this section lists
only names that must stay consistent across components.

### Gateway

Required: `KEYCLOAK_ISSUER`, `KEYCLOAK_CLIENT_ID`, `JWT_AUDIENCE`,
`SESSION_SECRET`, `GATEWAY_ROUTES`. `NO_AUTH=true` is development-only.

Optional groups:

- Browser/OIDC: `KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_PUBLIC_AUTHORIZATION_ENDPOINT`,
  `KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT`, `KEYCLOAK_PUBLIC_ISSUER`,
  `KEYCLOAK_USER_AGENT`, `COOKIE_SECURE`, `GATEWAY_PUBLIC_HOST`,
  `GATEWAY_ALLOWED_HOSTS`, `GATEWAY_BASE_PATH`, `TRUSTED_PROXIES`.
- Secrets: `GATEWAY_UPSTREAM_SECRET`, `GATEWAY_TUNNEL_SECRET`,
  `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL`, `GATEWAY_STRICT_STARTUP`.
- Limits and observability: `RATE_LIMIT_RPS`, `RATE_LIMIT_BURST`,
  `ACCOUNT_RATE_LIMIT_RPS`, `STREAM_MAX_PER_IDENTITY`, `STREAM_IDLE_TIMEOUT`,
  `METRICS_ALLOW_PRIVATE`, `METRICS_ALLOW_CIDRS`.
- Introspection: `TOKEN_INTROSPECTION`, `TOKEN_INTROSPECTION_TTL`,
  `TOKEN_INTROSPECTION_TIMEOUT_MS`, `TOKEN_INTROSPECTION_FAIL_CLOSED`,
  `KEYCLOAK_INTROSPECTION_ENDPOINT`, `KEYCLOAK_INTROSPECTION_CLIENT_ID`,
  `KEYCLOAK_INTROSPECTION_CLIENT_SECRET`.
- Runtime: `JWT_LEEWAY`, `SESSION_KEEP_ACCESS_TOKEN`, `RESOLVER`, `NGINX_WORKERS`.
- Route-specific: `BLAZEGRAPH_UPSTREAM`, `ES_UPSTREAM`, `DB_TUNNEL_UPSTREAM`,
  `DB_TUNNEL_ROLES`, `TUNNEL_SERVICE_ROLE`, `BACKEND_ENDPOINT`,
  `BACKEND_BUCKET`, `BACKEND_ACCESS_KEY`, `BACKEND_SECRET_KEY`,
  `USE_AWS_SIGNING`, `AWS_REGION`, and the test `JSON_*` interpolation variables.

Defaults, validation and the strict-startup rules are in
[`CONFIGURATION.md#gateway-environment-variables`](CONFIGURATION.md#gateway-environment-variables).

### Tunnel

Required: `GATEWAY_TUNNEL_SECRET`, `TUNNEL_SERVICES`. Optional:
`GATEWAY_TUNNEL_SECRET_PREVIOUS`, `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL`,
`TUNNEL_MAP_FILE`, `TUNNEL_ALLOW_HOST_TARGETS`, `TUNNEL_PATH_PREFIX`,
`TUNNEL_MAX_AGE`, `TUNNEL_ENFORCE_TOKEN_EXP`, `TUNNEL_MAX_PER_IDENTITY`,
`TUNNEL_MAX_FRAME_BYTES`, `PORT`, `LOG_LEVEL`. See
[`../tunnel/README.md#environment`](../tunnel/README.md#environment).

### Client

Required: `GATEWAY_WS_URL`, `KEYCLOAK_TOKEN_URL`, `KEYCLOAK_CLIENT_ID`, plus one
login flow (`USE_LOOPBACK_PKCE=1`, `USE_DEVICE_CODE=1`,
`USERNAME`/`PASSWORD` with `ALLOW_PASSWORD_GRANT=1`, or `REFRESH_TOKEN`).
Optional: `KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_AUTH_URL`, `KEYCLOAK_DEVICE_URL`,
`OAUTH_REDIRECT_URI`, `OAUTH_CALLBACK_TIMEOUT`, `TUNNEL_SERVICES`,
`GATEWAY_HTTP_URL`, `HTTP_SERVICES`, `LOCAL_BIND`, `LOCAL_PORT`,
`TOKEN_REFRESH_MARGIN`, `MAX_FRAME_BYTES`, `REFRESH_TOKEN_FILE`, `USER_AGENT`,
`ALLOW_NO_AUTH`, `ALLOW_INSECURE_TRANSPORT`, `LOG_LEVEL`. See
[`../client/README.md#configuration`](../client/README.md#configuration).

### Health endpoints

The gateway and tunnel expose unauthenticated `GET /healthz`; the gateway's
`/metrics` is internal-only. The client has no HTTP health endpoint. The images
and templates use these endpoints for Docker health checks.

## Compatibility matrix

| Gateway | Tunnel | Client | Status |
|---|---|---|---|
| 0.1.0 | 0.1.0 | 0.1.0 | **Supported** |
| 0.1.0 | 0.1.0 | not used | **Supported**; a WebSocket-capable TCP bridge may replace the client |
| 0.1.0 | not used | not used | **Supported**; gateway-only mode |
| any mix of release lines | | | **Unsupported**; no tested mixed-version matrix is published |

Use one release line for every component. Environment names, the route schema or
relay behaviour may differ between releases.

## Contract invariants

- **Tunnel path.** The route is `/tunnel`; the tunnel accepts
  `/<prefix>/<service>` for a key in `TUNNEL_SERVICES`. The path is a
  protocol-agnostic tunnel envelope; the tunnel never authenticates the end user.
- **Tunnel targets.** Targets are service DNS names in `TUNNEL_SERVICES` and the
  panel map. Host aliases, IP literals, metadata names and names resolving to
  loopback/link-local are rejected; the target is resolved once and pinned. See
  [`ACCESS_POLICY.md`](ACCESS_POLICY.md).
- **Authorization.** The gateway requires the route's base roles (`db-tunnel` in
  the shipped route) plus the service role from `service_role`
  (`/tunnel/mongo` needs `svc-mongo-tunnel`). A missing service segment is 400; a
  missing role is 403. The tunnel trusts only the gateway assertion.
- **Assertion header.** `X-Gateway-Secret` carries `GATEWAY_UPSTREAM_SECRET` to
  HTTP/WS upstreams and `GATEWAY_TUNNEL_SECRET` to tunnel routes. The tunnel
  rejects a missing or wrong value with 403; S3 endpoints never receive it.
- **Identity and CSRF.** After verification the gateway removes client-supplied
  `X-User`/`X-Email`/`X-Roles` and sets its own. Cookie-authenticated state
  changes require a same-origin or allow-listed `Origin`/`Referer`.
- **S3 Host.** A signing route sends the configured endpoint authority as the
  upstream `Host`; `s3.virtual_host` moves the bucket into that Host, and
  `s3.presigned_passthrough` presents the public Host for a capability URL. Signed
  bodies are capped at 16 MiB. See [`CONFIGURATION.md#s3-signing`](CONFIGURATION.md#s3-signing).
- **Stream lifetime.** The tunnel closes a connection with WebSocket 1001 after
  `TUNNEL_MAX_AGE` (±10% jitter). The gateway bounds idle time with
  `STREAM_IDLE_TIMEOUT`; it does not impose an absolute stream lifetime.
- **Route schema.** Lua and JSON routes share one schema. `ws_upstream` and
  signing `s3` routes require roles or `allow_all_authenticated = true`.
  `strip_prefix` and `app_subpath` are HTTP/WS-only; `app_subpath` adds
  `X-Forwarded-Prefix`. Per-route `rate_limit_rps`/`rate_limit_burst` override the
  authenticated bucket. Details and validation rules are in
  [`CONFIGURATION.md#adding-a-service`](CONFIGURATION.md#adding-a-service).
- **Panel coexistence.** Apply merges panel routes with unowned standalone routes
  and records ownership in `<routes_path>.managed`; a name collision returns
  `409 route_ownership_conflict` and writes nothing. See
  [`ROUTE_OWNERSHIP.md`](ROUTE_OWNERSHIP.md).
- **No webapp dependency.** No component reads the panel database, calls the
  panel API or requires a panel container. Gateway-only, gateway + tunnel and
  gateway + tunnel + client pass their checks with `webapp/` absent.

## Non-goals

Host administration surfaces (SSH, RDP, FTP, SCP/SFTP, SMB, VNC, Telnet, Docker
socket), direct service ports and Kafka are out of scope. The full policy is in
[`ACCESS_POLICY.md`](ACCESS_POLICY.md).

## Upgrade and verification

```bash
vindegis-client --version

docker inspect --format '{{ index .Config.Labels "org.opencontainers.image.title" }}' \
  vindegis-gateway vindegis-tunnel vindegis-client
docker inspect --format '{{ index .Config.Labels "org.opencontainers.image.version" }}' \
  vindegis-gateway vindegis-tunnel vindegis-client

docker compose --env-file deploy/standalone/gateway-only/.env.example \
  -f deploy/standalone/gateway-only/compose.yaml config --quiet
```

Build and deploy the same release line for gateway, tunnel and client, then
verify the labels and `--version` output above. Tagged releases and checksums are
not provided.
