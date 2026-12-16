# Development stack

Backing services, the gateway and the admin panel on one private network plus the
shared `vindegis-services` network.

| service | image | exposed as |
|---|---|---|
| `keycloak` (+ `keycloak-init`) | `quay.io/keycloak/keycloak:26.4`, seeded `vindegis` realm; data in `dev/keycloak/data` | `http://127.0.0.1:8081` |
| `minio` (+ `minio-init`) | `bitnamilegacy/minio` (archived 2025.5) | S3 at `http://gateway:8080/assets/...` (signed); console at `http://127.0.0.1:8080/minio/` |
| `elasticsearch` | 8.18.8, security off, 512 MB heap | `http://gateway:8080/es/...` |
| `mongodb` | `mongo:7.0` | `ws://gateway:8080/tunnel/mongo` |
| `tunnel` | `../tunnel` | internal only; gateway -> `tunnel:8080` |
| `gateway` | `..` | `http://127.0.0.1:8080` |
| `webapp-backend` | `../webapp/backend` (FastAPI + Docker socket) | `http://127.0.0.1:8000` |
| `webapp-frontend` | `../webapp` | `http://127.0.0.1:8090/vindegis/` |

## Run

    docker compose -f dev/docker-compose.yml up -d --build
    docker compose -f dev/docker-compose.yml ps
    docker compose -f dev/docker-compose.yml logs -f gateway webapp-backend webapp-frontend

Elasticsearch takes a few tens of seconds. The gateway and Keycloak wait for
healthchecks and the panel starts after them. `keycloak-init` prepares the
persistent data directory (UID/GID 1000, no world access). Keycloak imports
`dev/realm/vindegis-realm.json` only when that directory is empty; later restarts
keep the persisted realm.

## Panel-managed state

A non-empty `image` is **managed**: the panel owns Compose project/container
`vindegis-<slug>` and can Start, Stop, Restart, Apply container and
Delete/destroy. An empty `image` is **unmanaged**: no panel container, container
actions return `409 not_managed`, and only endpoints, routes, tunnel and roles are
stored. An unmanaged service whose slug matches a base Compose service is
**stack-backed**: the Environment tab writes a `0600` override and recreates only
that service, without editing the base Compose file.

There is no Compose-service selector. Presets (MinIO, MongoDB, Redis,
Elasticsearch) appear in the create form, not as main-list entries. In the base
stack:

* `minio` and `mongodb` are unmanaged stack-backed records;
* `redis` can be managed as `vindegis-redis`; the base compose has no Redis;
* seed `assets`, `es` and `tunnel` routes are standalone.

MinIO has **no direct host port**. The S3 API is reached through the gateway at
`/assets/...`, and the console at `/minio/`. The running console is the base
`minio` container (`minioadmin` / `minioadmin`; the panel Environment tab can
override this, in which case `BACKEND_ACCESS_KEY`/`BACKEND_SECRET_KEY` must
match). The console route is:

    { name = "minio", prefix = "/minio", login = true,
      upstream = "http://minio:9001", ws_upstream = "http://minio:9001",
      profile = "bulk", strip_prefix = true, app_subpath = true,
      allow_all_authenticated = true }

The gateway strips `/minio`, serves the console assets and the
`/ws/objectManager` WebSocket through the same route, and redirects `/minio` to
`/minio/` with **308**. MinIO derives `CONSOLE_SUBPATH` from
`MINIO_BROWSER_REDIRECT_URL=http://127.0.0.1:8080/minio/`. There is no direct
console tunnel or `9001` listener.

The MinIO preset instead models one service with S3 on 9000 at `/minio/assets`, a
whole-service S3 tunnel at `/minio/service` and the console HTTP + WebSocket on
9001 at `/minio/console`. The dev seed keeps its legacy `/minio/` record; the
database is not rewritten. Elasticsearch and MongoDB are not published to the
host. See [`../docs/ACCESS_POLICY.md`](../docs/ACCESS_POLICY.md).

## Admin panel

The panel is real: the SPA calls the FastAPI backend, which validates Keycloak
tokens against the realm JWKS and uses a service account for the Admin API.

* UI: `http://127.0.0.1:8090/vindegis/` (`admin` / `admin`); `/` redirects there.
* API docs: `http://127.0.0.1:8000/api/docs`
* Backend health: `http://127.0.0.1:8000/api/health`

Credentials: `admin`/`admin` (`vindegis-admin`), `operator`/`operator`
(`vindegis-operator`), `viewer`/`viewer` (`vindegis-viewer`), and `dev`/`dev`
(`vindegis-viewer` plus `db-tunnel`, `assets-reader`, `assets-writer`,
`svc-mongo-tunnel`, `svc-redis-tunnel`).

The panel is served under `/vindegis/` (`VITE_BASE=/vindegis/`, runtime
`APP_BASE_PATH`/`APP_API_BASE`); the frontend serves `/vindegis/config.js` from
`APP_*` and proxies `/vindegis/api/` to the backend. SQLite lives in
`webapp-data`; generated service Compose files live in `webapp-services`. Vite
dev on the host stays at the root:

    cd webapp/frontend
    npm install        # or npm ci
    npm run dev

Open `http://127.0.0.1:5173` and sign in as `admin`/`admin`. Vite proxies `/api`
to `http://127.0.0.1:8000`; `webapp/frontend/.env.development` supplies the
Keycloak values. Use `127.0.0.1`, not `localhost`, so the token issuer matches.
For a backend without Keycloak, set `WEBAPP_DEV=true` and put
`VITE_APP_AUTH_URL=` in `webapp/frontend/.env.development.local` (untracked).

Panel checks with a password-grant token:

    $token = (Invoke-RestMethod -Method Post `
      -Uri http://127.0.0.1:8081/realms/vindegis/protocol/openid-connect/token `
      -Body @{grant_type="password"; client_id="vindegis-admin"; username="admin"; password="admin"}).access_token
    Invoke-RestMethod http://127.0.0.1:8000/api/me -Headers @{Authorization="Bearer $token"}
    Invoke-RestMethod http://127.0.0.1:8000/api/users -Headers @{Authorization="Bearer $token"}
    Invoke-RestMethod http://127.0.0.1:8000/api/gateway/status -Headers @{Authorization="Bearer $token"}

Through the frontend nginx, use `http://127.0.0.1:8090/vindegis/api/me`.

## Routes

The gateway reads `dev/runtime/gateway/routes.json` (JSON array). That runtime file
is **ignored by git**. The tracked seed is
`dev/runtime/gateway/routes.example.json`, containing only the standalone routes
(`assets`, `es`, `tunnel`). If `routes.json` is missing:

    Copy-Item dev/runtime/gateway/routes.example.json dev/runtime/gateway/routes.json

Panel apply (`POST /api/gateway/apply`) merges owned routes after the standalone
routes, records ownership in `routes.json.managed`, and removes only previously
panel-managed routes. A name collision returns `409 route_ownership_conflict`
and writes nothing. After an edit, reload without restart:

    docker exec vindegis-gateway openresty -t
    docker exec vindegis-gateway openresty -s reload

`dev/routes.dev.lua` is an unmounted Lua reference copy. `routes.json`,
`routes.json.managed` and their `.bak` copies are runtime state; back them up
together. See [`../docs/ROUTE_OWNERSHIP.md`](../docs/ROUTE_OWNERSHIP.md).

## Keycloak

Admin console: `http://127.0.0.1:8081` (`admin` / `admin`).

Realm `vindegis`; clients `gateway`, `vindegis-admin` (public PKCE),
`vindegis-cli` (public; loopback PKCE + device code; password grant opt-in) and
`vindegis-admin-service` (confidential service account, secret
`dev-admin-service-secret`). The panel redirect URIs cover `/vindegis/` and the
Vite dev server (`:5173`). The service account has `realm-management` client
roles `view-users`, `query-users`, `manage-users`, `view-realm`, `manage-realm`.

| user | password | realm roles |
|---|---|---|
| `admin` | `admin` | `vindegis-admin` |
| `operator` | `operator` | `vindegis-operator` |
| `viewer` | `viewer` | `vindegis-viewer` |
| `dev` | `dev` | `vindegis-viewer`, `db-tunnel`, `assets-reader`, `assets-writer`, `svc-mongo-tunnel`, `svc-redis-tunnel` |

If your persistent Keycloak data predates the per-service tunnel roles, create
and assign them in the console (or reset that data directory) before using the
JWT override for `/tunnel/mongo` or `/tunnel/redis`.

The **base stack** runs the gateway with `NO_AUTH=true`, so gateway requests are
not authenticated. The gitignored `dev/docker-compose.override.yml` enables
JWT/OIDC with the public browser client `vindegis-admin`, while token/JWKS
requests stay on `http://keycloak:8080/realms/vindegis`. It sets
`KEYCLOAK_PUBLIC_AUTHORIZATION_ENDPOINT`,
`KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT` and `KEYCLOAK_PUBLIC_ISSUER`; Keycloak
runs with `KC_HOSTNAME=http://127.0.0.1:8081`. The webapp backend validates
tokens in either mode. Access tokens last five minutes; see
[`../docs/REVOCATION.md`](../docs/REVOCATION.md).

Keycloak data persists in `dev/keycloak/data` (ignored by git). Realm import only
runs when the directory is empty. To force a re-import (this deletes
runtime-created users and changes):

    docker compose -f dev/docker-compose.yml stop keycloak
    docker compose -f dev/docker-compose.yml run --rm keycloak-init sh -c "find /opt/keycloak/data -mindepth 1 -exec rm -rf {} +"
    docker compose -f dev/docker-compose.yml up -d keycloak-init keycloak

## Smoke checks

    curl -s 127.0.0.1:8080/healthz
    curl -s 127.0.0.1:8080/es | head -c 300        # cluster info, prefix stripped
    curl -s 127.0.0.1:8080/assets/hello.txt        # seeded, signed by the gateway
    curl -s 127.0.0.1:8000/api/health
    curl -sI 127.0.0.1:8090/ | head -n 5           # 302 -> /vindegis/
    curl -s 127.0.0.1:8090/vindegis/ | head -n 20  # SPA shell
    curl -s 127.0.0.1:8090/vindegis/config.js      # runtime auth config
    curl -s 127.0.0.1:8090/vindegis/api/health     # API through nginx

The WebSocket endpoint opens with any WS client at `ws://localhost:8080/tunnel/mongo`;
the tunnel connects to `mongodb:27017` and relays bytes (`docker compose logs
tunnel` shows `open service=mongo`). A Mongo driver cannot speak the WebSocket
protocol: the
client bridge below listens on a local TCP port and opens one WebSocket per
connection. A direct request to `tunnel:8080/tunnel/mongo` without
`X-Gateway-Secret` returns 403.

## MongoDB Compass / mongosh

    docker compose -f dev/docker-compose.yml -f dev/docker-compose.client.yml up -d --build

Compass: host `127.0.0.1`, port `27030`, no authentication, Direct Connection.
`mongosh "mongodb://127.0.0.1:27030"` works too. The bridge forwards through
gateway -> tunnel -> `mongodb:27017`. The gitignored override adds a Redis
listener at `127.0.0.1:6379` with mapping `redis=6379`, backed by the
panel-managed map entry `redis=redis:6379`. Raw TCP uses `/tunnel/redis`; the dev
`/redis` and `/mongodb` gateway routes are HTTP/WS panel routes.

Services have no native auth. The client sends `Authorization: Bearer <token>` on
each WebSocket handshake and the gateway validates it. The base stack
(`NO_AUTH=true`) bypasses that check; the override uses the seeded `dev`
credentials, and its `ALLOW_NO_AUTH` is valid only because the gateway also runs
`NO_AUTH=true`. The client publishes only `127.0.0.1:27030` plus the optional Redis
listener; there is no `9001` listener. Stop the bridge alone with:

    docker compose -f dev/docker-compose.yml -f dev/docker-compose.client.yml stop client

## Caveats

* **`NO_AUTH=true` on the base stack** means anyone who can reach port 8080 is
  allowed. Keep it on localhost; routes still declare roles or
  `allow_all_authenticated` explicitly.
* **Redis data is ephemeral.** The base compose has no Redis; a managed
  `vindegis-redis` starts empty.
* **MinIO image.** The base stack and the S3 e2e harness use the archived
  `bitnamilegacy/minio:latest`; floating dev tags (`minio`, `mc`) are deliberate.
  The gateway image is pinned.
* **Presets are create-form only.** The main list does not enumerate MinIO,
  MongoDB, Redis or Elasticsearch. Preset icon artwork is intentionally empty.
* **Dev credentials** (`minioadmin`, `dev-upstream-secret`,
  `dev-admin-service-secret`) are in the compose file and seeded bucket; never
  reuse them.
* **The panel mounts `/var/run/docker.sock`** and writes
  `dev/runtime/gateway`; it can control containers and routes. Every published
  host port is bound to `127.0.0.1` (8080/8081/8000/8090 as listed above).
* **Keycloak issuer.** Use `http://127.0.0.1:8081` (not `localhost`) for
  password-grant tests so `iss` matches `WEBAPP_KEYCLOAK_ISSUER`.
* **Tunnel limits.** The tunnel enforces the gateway assertion header, a 30 min
  (±10%) maximum age and a per-identity cap. The gateway also caps streams; with
  `NO_AUTH=true` identity falls back to the forwarded client IP.
