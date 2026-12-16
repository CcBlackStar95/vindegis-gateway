# Upgrades

Use source builds or locally built images and upgrade all components from the
**same source checkout/release line**. A mixed-version matrix is not provided.

## Before you start

1. Read the target checkout's `README.md`, `docs/COMPATIBILITY.md` and
   `client/CHANGELOG.md` for route/env changes and breaking behaviour.
2. Back up Keycloak data, the routes file and `.managed` sidecar, the tunnel map
   and the webapp DB; see [`BACKUP_RESTORE.md`](BACKUP_RESTORE.md).
3. Record the current image digests/source commit and the values of
   `SESSION_SECRET`, `GATEWAY_UPSTREAM_SECRET`, `GATEWAY_TUNNEL_SECRET`, issuer/client/audience and
   `TRUSTED_PROXIES`.
4. Have a maintenance window: replacing the gateway and tunnel closes open
   tunnels and drops in-flight requests.

## Order of operations

Upgrade from the inside out so the auth boundary is already in place when a new
service appears:

1. Keycloak realm changes (roles, clients, audience) needed by the target
   version. For per-service tunnel authorization, create and assign
   `svc-<service>-tunnel` for every tunnel user.
2. Tunnel image/package. It requires `GATEWAY_TUNNEL_SECRET` (the upstream-secret
   fallback is opt-in via `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL`) and
   accepts the same paths; no host port is published.
3. Gateway image/config. Keep the route file and `TRUSTED_PROXIES` from the
   backup until the new image starts cleanly.
4. Client package/CLI on user machines.
5. Webapp backend/frontend, if used. The panel is optional; the gateway does not
   depend on it.

## Route and environment compatibility

The current line adds fields rather than removing them:

* `service_role` (default `svc-%s-tunnel`) on the tunnel route. A token with only
  `db-tunnel` is refused for every service until the matching service role is
  assigned. This is the intended service-role behaviour; `TUNNEL_SERVICE_ROLE=off` is a
  legacy rollback, not a recommendation.
* `GATEWAY_STRICT_STARTUP=true` in standalone templates. It refuses
  `NO_AUTH=true`, a missing `SESSION_SECRET`, and a missing
  `GATEWAY_UPSTREAM_SECRET` when an HTTP/WS route has an upstream, and a
  distinct `GATEWAY_TUNNEL_SECRET` for tunnel routes.
* Trusted `X-Forwarded-Proto/Host/Port/For` behaviour. Behind a TLS edge, set
  `TRUSTED_PROXIES` before upgrading or login redirects/cookies may point at
  `http`.
* S3 routes now send the configured endpoint authority as the upstream `Host`
  (including a non-default port), matching the value SigV4 signs. Endpoints
  configured as `https://host:9443` therefore send `Host: host:9443`; verify
  host-sensitive S3-compatible servers after the upgrade.

Unknown route fields are refused at startup; this is intentional. Update the
route file with the target version before restarting the gateway.

## Procedure

```sh
# 1. Stop writers/clients that hold open tunnels.
docker compose -f <deployment>/compose.yaml stop client gateway tunnel webapp-backend

# 2. Update the checkout and rebuild the images from the same commit.
git fetch --all --tags
git checkout <target-tag-or-commit>
docker build -t vindegis-gateway:local .
docker build -t vindegis-tunnel:local tunnel/
docker build -t vindegis-client:local client/

# 3. Start the tunnel, then the gateway, then the webapp.
docker compose -f <deployment>/compose.yaml up -d --build tunnel gateway
docker compose -f <deployment>/compose.yaml up -d webapp-backend webapp-frontend  # if used

# 4. Start the client on user machines.
```

## Post-upgrade checks

* Gateway and tunnel `GET /healthz` return 200.
* The gateway startup log lists the expected routes and no warnings about
  missing roles/secrets.
* `GET`/`POST` through each public prefix works with a valid token; a token
  without the route role gets **403**.
* `/tunnel/<service>` opens with `db-tunnel` + `svc-<service>-tunnel`; the same
  token is refused on another service.
* Behind TLS, the upstream sees `X-Forwarded-Proto: https` and the public host.
* The panel, if present, validates/applies routes without a conflict and keeps
  unmanaged routes.
* Run the local suite on the built image: `tests/run.ps1` (Windows) or
  `tests/run.sh` (Linux), plus the Motor end-to-end harness in `tests/e2e/motor/` when
  a raw TCP path is used.

## Rollback

Restore the previous images/source, the routes file + `.managed`, the tunnel map
and (if used) the webapp DB and `WEBAPP_SECRET_KEY`. Restore Keycloak only if the
realm itself changed; otherwise keep the new roles, which old tokens ignore.
Re-run the post-upgrade checks. Rerun the previous suite if the rollback is not
an exact restoration.

## Secret rotation

Rotating `SESSION_SECRET` logs out every browser session; do it during the
window. Rotating `GATEWAY_TUNNEL_SECRET` requires changing the gateway and
tunnel; the tunnel accepts `GATEWAY_TUNNEL_SECRET_PREVIOUS` during the overlap,
so new connections keep working while old ones drain to `TUNNEL_MAX_AGE`.
`GATEWAY_UPSTREAM_SECRET` changes only the application upstream assertion; each
upstream should accept a `GATEWAY_UPSTREAM_SECRET_PREVIOUS` list during the
overlap. Rotating Keycloak signing keys follows Keycloak's own procedure; the
gateway refreshes the JWKS. The bearer-token window is `exp` + `JWT_LEEWAY`.
