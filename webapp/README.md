# Vindegis Console

Admin panel for the gateway: services, routes, environment variables, access and
deployments.

    webapp/
      backend/    FastAPI app (config, DB, auth, services, gateway apply)
      frontend/   Vue 3 + Vite shell and design system

## Backend development

From `webapp/backend`:

    python -m venv .venv
    .\.venv\Scripts\python -m pip install -r requirements-dev.txt
    .\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
    .\.venv\Scripts\python -m pytest

Linux/macOS use `.venv/bin/python`. Startup applies Alembic migrations and stores
SQLite at `WEBAPP_DB_URL` (default `./data/webapp.db`).

* Health: `http://127.0.0.1:8000/api/health` (database liveness; gateway
  reachability is reported by authenticated `/api/gateway/status`).
* OpenAPI: `http://127.0.0.1:8000/api/docs`.
* `/api/me` validates the Keycloak bearer token against the realm JWKS and
  returns the panel roles (`vindegis-admin`, `vindegis-operator`,
  `vindegis-viewer`).
* `/api/config` returns `public_gateway_url` and `base_path` for the service-row
  **Open** link. `/api/audit` is viewer-readable; `/api/settings` is admin-only
  and returns read-only settings plus `*_configured` flags, never secrets.
* `/api/presets` returns the create-form catalogue for MinIO, MongoDB, Redis and
  Elasticsearch (name, description, resolved image and endpoints). LTS tags are
  probed with the Docker CLI with a preferred-LTS fallback.

## Services, routes and deployment

`/api/services` is admin-write, viewer-read, and stores env values encrypted at
rest. `PATCH /api/services/{id}` updates a service; `ServiceOut` exposes `image`
(empty for unmanaged), `managed`, `stack_service`, and null
`container_name`/`deploy_path` for unmanaged services.

A service is **managed** when `image` is non-empty: the panel owns Compose
project/container `vindegis-<slug>` and can Start, Stop, Restart, Apply container
and Delete/destroy. An empty `image` is **unmanaged**: container actions return
`409 not_managed`, and only endpoints, routes, tunnel and roles are stored. An
unmanaged service whose slug matches a service in
`WEBAPP_STACK_COMPOSE_FILE` is **stack-backed** (`stack_service=true`): saving the environment writes a `0600`
override under `SERVICE_ROOT/.stack/` and recreates only that service; the base
file is not edited, and services with `build` or host bind mounts are refused.

Each service has one or more endpoints; exactly one is `default`. An endpoint has
an `internal_port`, full public prefix, route/access fields, `tunnel_enabled` and
optional `tunnel_name`. Route names are the slug for `default` and
`<slug>-<endpoint>` for extras. Compose exposes the unique sorted union of
endpoint ports. Legacy payloads with `route`/`internal_port`/`tunnel_enabled`
still update the default endpoint; new payloads use `endpoints`.

`/api/services/{id}/deploy|start|stop|restart` are operator actions; `status` is
viewer and `logs` is operator. Apply container renders `compose.yaml` + `.env`
(mode 0600) under the deploy directory, validates with
`docker compose config -q`, runs `stop <slug>`, `rm -f <slug>` and `up -d`, then
reports the `ps --format json` state. Stop uses `stop`, not `down`. Delete removes
routes/tunnel and, for managed services, destroys the Compose project.
`POST /api/services/{id}/env/stack` applies a saved environment to a stack-backed
service.

`advanced_yaml` is a service-level mapping restricted to non-identity Compose
fields (`ulimits`, `sysctls`, `tmpfs`, `mem_limit`, `cpus`, `depends_on`,
`logging`, `stop_grace_period`, `entrypoint`, etc.). Image, networks, ports,
volumes, privileges and Docker-socket mounts are panel-managed and rejected.
`advanced_yaml.environment` is the exception: it merges extra scalar keys into
the generated `environment`, but the Environment tab remains the canonical
encrypted store. A key present in both places returns `409 env_key_conflict`. Keys
must match `[A-Za-z_][A-Za-z0-9_]*`; nested maps/lists are refused.

`/api/gateway/validate`, `/apply` and `/status` render enabled service routes,
test with `openresty -t`, reload and check `/healthz`. Apply merges panel routes
with the standalone routes it does not own, tracks ownership in
`<routes_path>.managed`, returns `409 route_ownership_conflict` on a collision,
and restores both files on failure. See
[`../docs/ROUTE_OWNERSHIP.md`](../docs/ROUTE_OWNERSHIP.md).

Tunnel-enabled endpoints of enabled services are written to
`WEBAPP_TUNNEL_MAP_PATH`; the backend rewrites atomically after each committed
create/update/delete and at startup. See
[`../docs/TUNNEL_MAP.md`](../docs/TUNNEL_MAP.md).

`/api/users`, `/api/users/{id}/roles`, `/api/users/{id}/send-actions-email` and
`/api/users/sync` are admin-only and call the Keycloak Admin API. Role updates
replace only `svc-*` realm roles, preserve panel and other roles, create missing
`svc-*` roles, validate the role against existing services (`422
unknown_service_role`) and audit every attempt. The last enabled panel
administrator cannot be disabled or deleted (`409 last_admin`). `sync` triggers
every configured Keycloak User Storage Provider. `/api/groups` and
`/api/groups/{id}/roles|members` manage `svc-*` group role mappings and audit
`group.create`, `group.roles` and `group.members`.

## Environment

All settings use the `WEBAPP_` prefix. Key values:

| variable | default | purpose |
|---|---|---|
| `DEV` | `false` | bypass authentication with a local admin identity; logs a warning |
| `DB_URL` | `sqlite:///./data/webapp.db` | SQLModel/Alembic database |
| `MAX_BODY_BYTES` | `1048576` | largest accepted `Content-Length` on writes |
| `RATE_LIMIT_ENABLED` | `true` | enable the per-client fixed-window limit on `/api` |
| `RATE_LIMIT_REQUESTS` | `1200` | requests allowed per client per window |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | fixed window length |
| `SECRET_KEY` | empty | Fernet key/passphrase for env values; required outside `DEV` |
| `SECRET_KEY_PREVIOUS` | empty | previous key(s) accepted during rotation |
| `KEYCLOAK_URL` | empty | Keycloak base URL reachable from the backend, including any proxy prefix |
| `KEYCLOAK_REALM` | `vindegis` | realm name |
| `KEYCLOAK_CLIENT_ID` | `vindegis-admin` | expected `azp`/audience |
| `KEYCLOAK_AUDIENCE` | empty | comma-separated audience override |
| `KEYCLOAK_ISSUER` | derived | issuer override for split hostnames |
| `KEYCLOAK_JWKS_URL` | derived | JWKS override |
| `KEYCLOAK_USER_AGENT` | requests default | User-Agent for Keycloak requests when a WAF rejects the default |
| `KEYCLOAK_ADMIN_CLIENT_ID` | `vindegis-admin-service` | confidential Admin API client |
| `KEYCLOAK_ADMIN_CLIENT_SECRET` | empty | enables user/role endpoints |
| `KEYCLOAK_ADMIN_VERIFY_TLS` | `true` | verify the Keycloak TLS certificate |
| `AUTH_LEEWAY_SECONDS` | `10` | clock skew for `exp`/`nbf` |
| `PUBLIC_GATEWAY_URL` | derived | public gateway base for the **Open** link; derived from `CLIENT_GATEWAY_WS_URL` when empty |
| `CLIENT_GATEWAY_WS_URL` | empty | public `wss://` tunnel URL for the client-compose download |
| `CLIENT_TOKEN_URL` | derived | token URL embedded in the client compose |
| `CLIENT_KEYCLOAK_ID` | `vindegis-cli` | public client id embedded in the client compose |
| `SERVICE_ROOT` | `/srv/vindegis/services` | parent of service deploy directories |
| `SERVICE_NETWORK` | `vindegis-services` | external compose network |
| `GATEWAY_CONTAINER` | `vindegis-gateway` | container for `docker exec` |
| `GATEWAY_ROUTES_PATH` | `/gateway-config/routes.json` | live routes file |
| `GATEWAY_ROUTES_MODE` | `0644` | mode for the panel-written routes file |
| `TUNNEL_MAP_PATH` | `/tunnel-config/services.json` | panel-written tunnel map |
| `TUNNEL_ALLOW_HOST_TARGETS` | `false` | allow the opt-in unmanaged `tunnel_host` |
| `STACK_COMPOSE_FILE` | empty | base Compose file for stack-backed overrides |
| `STACK_PROJECT_DIR` | compose file parent | host-visible project directory |
| `STACK_PROJECT` | compose `name` or directory | project name for the override apply |
| `DOCKER_BINARY` | `docker` | CLI path |

The complete set of settings, including role-name, timeout and dev-identity
overrides, is in `webapp/backend/app/config.py`.

`WEBAPP_DEV=true` is a development shortcut. A body over a declared
`MAX_BODY_BYTES` returns `413 payload_too_large` before authentication; the admin
nginx also sets `client_max_body_size 1m`. The `/api` limiter is a per-process
fixed window and returns `429 rate_limited` with `Retry-After`. It is a guardrail,
not DDoS protection: counters are per process, so keep one worker, keep the panel
on localhost/private VPN or own the edge limit, and do not expose backend port
8000 directly.

The dev runtime routes file `dev/runtime/gateway/routes.json` is ignored by git;
the tracked `routes.example.json` is the standalone seed (`assets`, `es`,
`tunnel`). Copy it first if `routes.json` is missing. Apply writes or merges the
ignored file and records ownership in the ignored `.managed` sidecar. For a local
backend against the dev stack:

    $env:WEBAPP_GATEWAY_ROUTES_PATH="C:\...\Vindegis\dev\runtime\gateway\routes.json"
    $env:WEBAPP_GATEWAY_CONTAINER="vindegis-gateway"
    $env:WEBAPP_SECRET_KEY="dev-only-passphrase"
    $env:WEBAPP_KEYCLOAK_URL="http://127.0.0.1:8081"
    $env:WEBAPP_KEYCLOAK_ADMIN_CLIENT_ID="vindegis-admin-service"
    $env:WEBAPP_KEYCLOAK_ADMIN_CLIENT_SECRET="dev-admin-service-secret"

Each `${NAME}` rendered for an S3 route must also be declared with `env NAME;` in
the gateway `nginx.conf`. S3 endpoints expose a `region` and encrypted
access/secret credentials, plus a **Virtual-hosted bucket addressing** checkbox
mapping `bucket.endpoint` into the Host (path-style stays the default). A bucket
S3 route proxies one bucket only; use the `tcp` tunnel endpoint for whole-service
access.

## Authentication and MFA

The panel uses Keycloak's browser authorization-code + PKCE flow, so realm OTP or
WebAuthn policy applies without panel code changes. The CLI client uses loopback
PKCE or device code; the password grant is opt-in, bypasses MFA, and must not be
used where MFA is enforced.

## Versioning and concurrency

The panel uses optimistic concurrency. `PATCH /api/services/{id}` requires the
current `version` and returns `409 version_conflict` with `current_version` when
stale. `DELETE` accepts an optional `version`; `PUT /api/services/{id}/env`
increments the version without requiring one. Successful service and environment
updates increment the version for later PATCHes.

## Frontend development

The Compose dev stack must already be running. Keep it up and run Vite on the
host:

    cd webapp/frontend
    npm install        # or npm ci
    npm run dev

Use `npm.cmd` on Windows PowerShell. Open `http://127.0.0.1:5173` and sign in as
`admin` / `admin`; Vite proxies `/api` to `127.0.0.1:8000`. Use `127.0.0.1`, not
`localhost`, so the token issuer matches. Auth values come from
`webapp/frontend/.env.development` (tracked, no secrets); the redirect URI follows
the browser origin. For a no-Keycloak backend, set `WEBAPP_DEV=true` and create
`webapp/frontend/.env.development.local` with `VITE_APP_AUTH_URL=`.

The service form has an Endpoints section with add/remove/edit cards, one required
`default`, and `/<slug>/<endpoint>` suggestions for extras. The detail view has an
Endpoints tab and marks edits pending until the gateway configuration is applied.
The `Panel manages this container` toggle controls management; saving
container-affecting changes auto-calls Apply container, while route/role/prefix-only
and unmanaged edits do not.

Production build: `npm run build` writes `dist/`. The build base is
`process.env.VITE_BASE || "./"`; the Docker build passes `VITE_BASE=/vindegis/`.
The build does not read `.env.development`, so the dev auth URL is never baked in.

Brand assets: `public/vindegis-logo.svg` is the landscape logo source and
`public/vindegis-mark.svg` is the circular badge used by the README, favicon and
rail. Regenerate the mark from the logo when the emblem changes.

Unit check: `npm.cmd run test:unit` runs the log-XSS regression
(`tests/log-xss.mjs`) against `src/components/LogOutput.vue` through Vite SSR.
`LogOutput.vue` uses text interpolation only and is used for deploy output and
container logs.

End-to-end: `npm.cmd run test:e2e` runs the Playwright suite against the dev stack.
It logs in as `admin`, creates a route-only service, applies routes, and asserts
that a disabled user's existing token introspects as inactive.
`E2E_DEPLOY=1` adds a managed `busybox` deploy/cleanup. Traces and screenshots are
retained on failure and ignored by git.

## Base path

`public/config.js` loads before the bundle and sets `window.__ENV__` from
`APP_*` variables (`APP_BASE_PATH`, `APP_API_BASE`, `APP_ENV`, `APP_AUTH_URL`,
`APP_REALM`, `APP_CLIENT_ID`, `APP_AUTH_SCOPE`, `APP_AUTH_REDIRECT_URI`). The
container entrypoint rewrites it from the environment. `src/config.js` falls back
to matching `VITE_APP_*` values for development.

* `APP_BASE_PATH=/` is the dev default.
* The production base is `/vindegis/`: build with `VITE_BASE=/vindegis/`, serve
  `http://127.0.0.1:8090/vindegis/`, set `APP_API_BASE=/vindegis/api`, and
  register that redirect URI in Keycloak. The Vite dev server stays at `:5173`.
* For another reverse proxy prefix, set `APP_BASE_PATH=/prefix/`, build with
  `VITE_BASE=/prefix/`, and strip the prefix at the proxy.

## Production panel

`docker-compose.webapp.yml` is a single-host panel template. The gateway and
tunnel are separate deployments.

1. Create the external network and writable directories:

   ```sh
   docker network create vindegis-services
   mkdir -p data services runtime/gateway runtime/tunnel
   sudo chown -R 10001:10001 data services runtime/gateway runtime/tunnel
   ```

2. Copy `.env.example` to `.env`, fill the Keycloak values and secrets, and set
   `DOCKER_SOCKET_GID` to the host Docker socket group.

3. Start the panel and open `http://127.0.0.1:8090/vindegis/`:

   ```sh
   docker compose -f docker-compose.webapp.yml up -d --build
   ```

The backend runs as UID 10001, the frontend as `nginx`; both carry healthchecks.
Mount `runtime/gateway` and `runtime/tunnel` into the gateway and tunnel so they
read the generated routes and map. The panel mounts the Docker socket and is
root-equivalent: keep it on localhost or a private VPN. Deletes keep files and
volumes by design.

## Theme and internationalisation

Light is the default when the OS expresses no preference; otherwise the first
visit follows `prefers-color-scheme`. The topbar toggle stores the choice under
`vindegis-theme`, and an inline script applies it before the bundle to avoid a
flash. Both palettes live in `src/styles/tokens.scss`.

Every visible string is a key in `src/locales/en.json`; components call `t(...)`.
Adding a locale is a new message file plus the locale switch. There is no Italian
copy yet.

## Panel behaviour and roles

Route apply is a merge, the tunnel map is written atomically, and managed vs
unmanaged follows `image`; the canonical details are in
[`../docs/ROUTE_OWNERSHIP.md`](../docs/ROUTE_OWNERSHIP.md),
[`../docs/TUNNEL_MAP.md`](../docs/TUNNEL_MAP.md) and
[`../docs/CONFIGURATION.md`](../docs/CONFIGURATION.md). Panel roles
(`vindegis-admin`, `vindegis-operator`, `vindegis-viewer`) are global. Disabled
users keep access tokens until `exp` unless `TOKEN_INTROSPECTION` is enabled; see
[`../docs/REVOCATION.md`](../docs/REVOCATION.md).
