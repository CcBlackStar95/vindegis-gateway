# Running without the webapp

The webapp is an optional management plane, never a runtime dependency. The
gateway, tunnel and client run from a route file and environment/secret files;
none of them calls the panel or reads its database.

## Common preparation

1. Create the OIDC realm, clients and roles in Keycloak. The scripted bootstrap
   is [`../../deploy/standalone/keycloak/bootstrap.py`](../../deploy/standalone/keycloak/bootstrap.py);
   see its README for environment values.
2. Generate secrets with `openssl rand -hex 32`: `SESSION_SECRET`,
   `GATEWAY_UPSTREAM_SECRET` and `GATEWAY_TUNNEL_SECRET` (the tunnel secret must
   differ). A confidential client also needs its own `KEYCLOAK_CLIENT_SECRET`.
3. Put TLS in front of the gateway, set `TRUSTED_PROXIES` and
   `COOKIE_SECURE=true`; see [`TLS_EDGE.md`](TLS_EDGE.md).
4. Keep gateway, tunnel and client on loopback/private networks; services publish
   no host ports ([`../ACCESS_POLICY.md`](../ACCESS_POLICY.md)).

The templates set `GATEWAY_STRICT_STARTUP=true`. Startup fails if `NO_AUTH=true`,
`SESSION_SECRET` is missing, an HTTP/WebSocket route lacks
`GATEWAY_UPSTREAM_SECRET`, or a tunnel route lacks a distinct
`GATEWAY_TUNNEL_SECRET`.

## Supported modes

Use the quickstarts in
[`../../deploy/standalone/README.md#quickstart-gateway-only`](../../deploy/standalone/README.md#quickstart-gateway-only)
and the server/client sections for the full commands.

| Mode | Template | Verify |
|---|---|---|
| Gateway only (HTTP/S3/WebSocket) | `deploy/standalone/gateway-only/` | `GET /healthz`; `/app/` with `app-user` succeeds and without it returns 403 |
| Gateway + tunnel (raw TCP) | `deploy/standalone/server/` | a WebSocket bridge to `wss://<gateway>/tunnel/<service>` with `db-tunnel` + `svc-<service>-tunnel`; a missing role is 403 |
| Gateway + tunnel + client | server template plus `deploy/standalone/client/` | connect an unmodified TCP client to `127.0.0.1:<port>`; the client publishes loopback only |

Raw TCP needs the tunnel; gateway-only cannot serve it. A token with only
`db-tunnel`, or with a role for another service, gets **403**. The tunnel must
have no published port, and a direct connection without `X-Gateway-Secret` must
get **403**. Unknown tunnel names return **404**; host aliases and IP literals are
rejected at startup/map load.

The client obtains a fresh access token per connection and refreshes it; tokens
are never logged. The server never pushes a client map or opens a port on the
user's machine. The tunnel target list remains an allowlist.

## Adding a route without the panel

Edit the mounted routes file and restart the gateway. Lua and JSON routes use the
same fields; `nginx.conf` must list any new environment variable in its `env`
block. At minimum:

* HTTP: `name`, `prefix`, `upstream`, and `roles` (or
  `allow_all_authenticated` for an explicit decision);
* WebSocket/raw TCP: `ws_upstream`, `profile = "stream"`, `roles`, and
  `service_role` for per-service authorization;
* S3: `s3.endpoint`, `s3.bucket`, and `roles` when signing is enabled.

A bad route, a missing signing key, or a ws/signing route without roles stops
startup. Check the gateway log for the route name. Full fields and validation
rules are in [`../CONFIGURATION.md#adding-a-service`](../CONFIGURATION.md#adding-a-service).

## Coexistence with the panel

Adding the panel later must not remove standalone routes. The panel writes a
`<routes_path>.managed` sidecar listing only its own route names and preserves
unmanaged routes; collisions return **409 route_ownership_conflict**. See
[`../ROUTE_OWNERSHIP.md`](../ROUTE_OWNERSHIP.md). Back up the routes file and the
sidecar together before the first panel apply.
