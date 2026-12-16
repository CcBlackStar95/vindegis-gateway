# Vindegis configuration reference

This is the detailed reference behind the short [README](../README.md). It covers
every gateway environment variable, the route fields, panel behaviour, presets,
proxy profiles, S3 signing, WebSocket/stream routes, observability and the
security limits.

For the versioned cross-component contract see
[`COMPATIBILITY.md`](COMPATIBILITY.md). For exposure rules see
[`ACCESS_POLICY.md`](ACCESS_POLICY.md).

## Gateway environment variables

| Variable | Default | Meaning |
|---|---|---|
| `KEYCLOAK_ISSUER`, `KEYCLOAK_CLIENT_ID` | – | required unless `NO_AUTH=true` |
| `KEYCLOAK_CLIENT_SECRET` | unset | only for confidential clients (public/PKCE clients need none) |
| `KEYCLOAK_PUBLIC_AUTHORIZATION_ENDPOINT` | unset = `KEYCLOAK_ISSUER` + auth path | browser-facing authorization URL for `login = true` routes; token/JWKS stay on `KEYCLOAK_ISSUER` |
| `KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT` | unset | browser-facing logout URL; optional |
| `KEYCLOAK_PUBLIC_ISSUER` | `KEYCLOAK_ISSUER` | expected ID-token `iss` when Keycloak publishes a public issuer (for example behind Docker DNS); must match the `iss` Keycloak returns |
| `KEYCLOAK_USER_AGENT` | lua-resty-http default | User-Agent sent on token/discovery/JWKS/introspection requests; set when a WAF in front of Keycloak rejects the default (login fails with `JSON decoding failed`) |
| `SESSION_SECRET` | random per container start | **set it** (same value on every replica). Whoever knows it can forge a login session, so there is deliberately no default in the image |
| `JWT_LEEWAY` | `10` | seconds of clock tolerance on `exp`/`nbf` |
| `SESSION_KEEP_ACCESS_TOKEN` | `true` | `false` roughly halves the session cookie; roles are then only available if your id_token carries them |
| `NGINX_WORKERS` | `auto` | `worker_processes` |
| `JWT_AUDIENCE` | client id | comma-separated accepted `aud`/`azp` values |
| `CORS_ALLOWED_ORIGINS` | unset = no CORS headers | comma-separated origins, or `*` (reflects any origin; not recommended) |
| `COOKIE_SECURE` | `true` | set `false` only for plain-http development |
| `NO_AUTH` | `false` | disables authentication on every route (logged as a warning) |
| `AUTH_DEBUG` | `false` | include the verification error in 401 bodies |
| `TOKEN_INTROSPECTION` | `false` | optional: verify each bearer/`auth_token` JWT against Keycloak's introspection endpoint (cached) so a disabled/revoked user is cut off within `TOKEN_INTROSPECTION_TTL`; needs a confidential introspection client |
| `KEYCLOAK_INTROSPECTION_ENDPOINT` | `<KEYCLOAK_ISSUER>/protocol/openid-connect/token/introspect` | introspection endpoint reachable from the gateway |
| `KEYCLOAK_INTROSPECTION_CLIENT_ID`, `KEYCLOAK_INTROSPECTION_CLIENT_SECRET` | – | confidential Keycloak client allowed to introspect the gateway's tokens |
| `TOKEN_INTROSPECTION_TTL` | `10` | seconds to cache an introspection result (1–60) |
| `TOKEN_INTROSPECTION_TIMEOUT_MS` | `500` | total per-call timeout (50–5000) |
| `TOKEN_INTROSPECTION_FAIL_CLOSED` | `false` | also refuse during an outage; a 4xx/TLS misconfiguration always fails closed |
| `RESOLVER` | first nameserver in `/etc/resolv.conf` | DNS for upstream names; `/etc/hosts` is checked first when routes load (reload after changing it) |
| `GATEWAY_ROUTES` | `/usr/local/openresty/nginx/conf/routes.lua` | route table |
| `STREAM_MAX_PER_IDENTITY` | `10` | concurrent websocket/stream connections per identity (`sub`); `0` disables the cap |
| `STREAM_IDLE_TIMEOUT` | `1h` | idle timeout for both directions of a stream/WebSocket (`proxy_send_timeout`/`proxy_read_timeout`). Positive nginx time matching `^[0-9]+(ms\|s\|m\|h\|d)?$`; a bare number means seconds. Invalid or zero values refuse startup |
| `GATEWAY_UPSTREAM_SECRET` | unset | shared secret sent to HTTP/WS upstreams as `X-Gateway-Secret` (never to S3); upstreams should reject requests without it |
| `GATEWAY_TUNNEL_SECRET` | unset | assertion sent only on tunnel routes and required by the tunnel. Required when a tunnel/`service_role` route exists; must differ from `GATEWAY_UPSTREAM_SECRET` in strict mode. There is no fallback by default |
| `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL` | `false` | legacy compatibility: when no `GATEWAY_TUNNEL_SECRET` is set, let the tunnel accept `GATEWAY_UPSTREAM_SECRET`; logs a warning and is rejected by `GATEWAY_STRICT_STARTUP` |
| `GATEWAY_TUNNEL_SECRET_PREVIOUS` | unset | tunnel server only: comma-separated previous values accepted during a rotation overlap; the gateway still sends the current value |
| `GATEWAY_STRICT_STARTUP` | `false` | fail-closed production mode: forbids `NO_AUTH`; requires `SESSION_SECRET`, `GATEWAY_UPSTREAM_SECRET` for every HTTP/WS route with an upstream, and a distinct `GATEWAY_TUNNEL_SECRET` plus `service_role` for every tunnel route; rejects placeholder or short (<16 character) secrets, `CORS_ALLOWED_ORIGINS=*`, `TRUSTED_PROXIES=0.0.0.0/0`/`::/0`, `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL`, and `TUNNEL_SERVICE_ROLE=off`/`none`. Set by the standalone templates |
| `GATEWAY_PUBLIC_HOST` | unset | canonical public `host[:port]` used for browser-facing URLs such as the OIDC redirect URI; when unset, a trusted forwarded Host is used |
| `GATEWAY_ALLOWED_HOSTS` | unset | comma-separated Host allow-list for accepting a direct Host in browser-facing URLs; `localhost` and IP literals are always accepted |
| `GATEWAY_BASE_PATH` | unset | public path prefix stripped by the TLS edge (for example `/proxy-gateway`); prepended to OIDC `redirect_uri`, logout and session cookie paths. Must start with `/`, contain no `//` or trailing slash |
| `TRUSTED_PROXIES` | unset | comma-separated CIDRs of the TLS edge/load balancer. Only these peers may set `X-Forwarded-Proto`, `X-Forwarded-Host`, `X-Forwarded-Port` and `X-Forwarded-For`; untrusted values are ignored. Also drives real-IP processing for rate limits |
| `METRICS_ALLOW_PRIVATE` | `false` | allow RFC1918 peers to read `/metrics` (loopback-only by default; Docker Desktop/WSL can present host-published clients as private) |
| `METRICS_ALLOW_CIDRS` | unset | comma-separated extra CIDRs allowed to read `/metrics`; wildcards are refused |
| `RATE_LIMIT_RPS` | `50` | per-client-address request rate for default, bulk and stream routes; `off` disables |
| `RATE_LIMIT_BURST` | `100` | burst allowance above `RATE_LIMIT_RPS` |
| `ACCOUNT_RATE_LIMIT_RPS` | `20` | authenticated requests per second per verified `iss` + `sub` + route (1 s fixed window); `off` disables |
| `BLAZEGRAPH_UPSTREAM` | unset | enables the `/blazegraph` route, e.g. `http://blazegraph:9999` |
| `ES_UPSTREAM` | unset | enables the `/es` route used by the dev stack, e.g. `http://elasticsearch:9200` |
| `BACKEND_ENDPOINT`, `BACKEND_BUCKET`, `BACKEND_ACCESS_KEY`, `BACKEND_SECRET_KEY`, `USE_AWS_SIGNING`, `AWS_REGION` | unset / `us-east-1` | enables the `/assets` S3 route |
| `DB_TUNNEL_UPSTREAM`, `DB_TUNNEL_ROLES` | unset / `db-tunnel` | enables the `/tunnel` raw-TCP-over-WebSocket route (e.g. `http://tunnel:8080`) |
| `TUNNEL_SERVICE_ROLE` | `svc-%s-tunnel` | role pattern for the service after `/tunnel/`; `/tunnel/mongo` requires `svc-mongo-tunnel` in addition to the base tunnel role. `off` restores the legacy one-role-for-all behaviour (not recommended) |

A bad configuration (missing issuer, invalid route, signing without keys…)
makes nginx **refuse to start** with a clear message. The optional
`KEYCLOAK_PUBLIC_*` values must be absolute `http://` or `https://` URLs; an
invalid value also refuses startup.

The browser login flow can use a different authorization endpoint from the
token and JWKS back-channel: set `KEYCLOAK_PUBLIC_AUTHORIZATION_ENDPOINT` (and
optionally `KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT`) to the URL the browser can
reach, keep `KEYCLOAK_ISSUER` on the internal URL the gateway can reach, and set
`KEYCLOAK_PUBLIC_ISSUER` to the `iss` that Keycloak actually returns in the ID
token. Bearer token verification keeps using the internal JWKS.

Behind a TLS edge, set `TRUSTED_PROXIES` to the proxy CIDRs and have it send
`X-Forwarded-Proto`, `X-Forwarded-Host`, `X-Forwarded-Port` and
`X-Forwarded-For`. The gateway then builds the upstream `Host`,
`X-Forwarded-*`, the OIDC callback URL and prefix `Location` rewrites from the
public values. Values from any other peer are ignored and replaced, so a direct
client cannot spoof them. See [`runbooks/TLS_EDGE.md`](runbooks/TLS_EDGE.md).

When the edge mounts the gateway under a path prefix and strips it before
forwarding (for example `/proxy-gateway` -> gateway `/`), set
`GATEWAY_BASE_PATH=/proxy-gateway`. Routes still match on the stripped path;
the gateway prepends the prefix to browser-facing OIDC `redirect_uri`, logout,
session cookie and upstream-redirect URLs. Register the prefixed callback in
Keycloak and make the edge strip exactly that prefix.

## Configuration reference for the other components

The table above is the gateway. The tunnel, client and panel have their own
environment contracts:

| Component | Variables |
|---|---|
| Tunnel | [`../tunnel/README.md`](../tunnel/README.md#environment): `GATEWAY_TUNNEL_SECRET`, `GATEWAY_TUNNEL_SECRET_PREVIOUS`, `TUNNEL_SERVICES`, `TUNNEL_ALLOW_HOST_TARGETS`, `TUNNEL_MAP_FILE`, `TUNNEL_PATH_PREFIX`, `TUNNEL_MAX_AGE`, `TUNNEL_ENFORCE_TOKEN_EXP`, `TUNNEL_MAX_PER_IDENTITY`, `TUNNEL_MAX_FRAME_BYTES`, `PORT`, `LOG_LEVEL` |
| Client | [`../client/README.md`](../client/README.md#configuration): `GATEWAY_WS_URL`, `TUNNEL_SERVICES`, `GATEWAY_HTTP_URL`, `HTTP_SERVICES`, the `KEYCLOAK_*`/OAuth login variables, `LOCAL_BIND`, `TOKEN_REFRESH_MARGIN`, `MAX_FRAME_BYTES`, the `ALLOW_*` overrides |
| Panel | [`../webapp/README.md`](../webapp/README.md): backend `WEBAPP_*` and frontend `APP_*`/`VITE_*` variables, plus the dev/production Compose files |
| Keycloak | [`../deploy/standalone/keycloak/README.md`](../deploy/standalone/keycloak/README.md) |

## Adding a service

Mount your own `routes.lua` (see the comments in the shipped one) and add any
new variables it reads to the `env` list in `nginx.conf`:

    { name = "grafana", prefix = "/grafana", upstream = "http://grafana:3000", login = true }

Every route field the gateway accepts:

| Field | Type | Meaning |
|---|---|---|
| `name` | string | unique route id (panel: the slug, or `<slug>-<endpoint>`) |
| `prefix` | string | public path prefix |
| `upstream` | `http(s)://host:port` | HTTP upstream; `profile` may be `default` or `bulk` |
| `ws_upstream` | `http(s)://host:port` | WebSocket upstream (no path); upgrades use the stream profile |
| `roles` | list | **any one** of these realm/client roles is required |
| `write_roles` | list | **any one** of these roles is required for non-GET/HEAD/OPTIONS |
| `allow_all_authenticated` | boolean | deliberately skip the role requirement (default false) |
| `login` | boolean | enable the OIDC browser session and redirect for navigations |
| `strip_prefix` | boolean | remove `prefix` before proxying |
| `app_subpath` | boolean | implies `strip_prefix` and adds `X-Forwarded-Prefix` |
| `profile` | `default`/`bulk`/`stream` | proxy profile (see below) |
| `service_role` | pattern, e.g. `svc-%s-tunnel` | per-service tunnel authorization from the first path segment |
| `tunnel` | boolean | mark a tunnel route; requires `ws_upstream` and sends the tunnel secret |
| `keep_cookies` | boolean | forward the gateway's own `auth_token` and `<name>_oidc` cookies to the upstream; default false |
| `s3` | table | `endpoint`, `bucket`, `signing`, `access_key`, `secret_key`, `region`, `virtual_host`, `presigned`, `presigned_passthrough`; cannot combine with `upstream`/`ws_upstream`/`profile`/`strip_prefix` |
| `rate_limit_rps` | integer ≥ 0 | per-account requests/second for this route; `0` disables |
| `rate_limit_burst` | integer ≥ 1 | fixed-window capacity; requires `rate_limit_rps` and must be ≥ it |

A `ws_upstream` route must name `roles` or set `allow_all_authenticated = true`.
A signing `s3` route must name **both** `roles` and `write_roles`, or set
`allow_all_authenticated = true`. A plain `upstream` route without a role
decision starts with a warning. `roles`/`write_roles` require **any** of the
listed roles, not all.

For `login = true` routes register `https://<host><prefix>/callback` as a valid
redirect URI in Keycloak. The session cookie is `<name>_oidc`, scoped to `<prefix>`.
`<prefix>/logout` clears that session and, when
`KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT` is set, redirects to the IdP end-session
endpoint with the `id_token_hint`.

A route can strip its public prefix with `strip_prefix = true`, so the upstream
sees `/users` for `/my-app/users`. Like Apache's `ProxyPass`/`ProxyPassReverse`
pair, the gateway also rewrites 3xx `Location` values back under the prefix:
local paths and same-host/upstream absolute URLs become `/<prefix>/<path>`
(including the query string), while external absolute URLs (Keycloak, OAuth
providers) are unchanged.

An app that also needs to know its public prefix can use `app_subpath = true`.
It implies `strip_prefix` and adds `X-Forwarded-Prefix: <prefix>` to the upstream
(HTTP and WebSocket handshakes); stripping and `Location` rewriting are the same
as plain `strip_prefix`. Neither field is valid on S3 routes. The gateway removes
any client-supplied `X-Forwarded-Prefix`; only `app_subpath` sets it. This mode
helps apps with a configurable native base path. It does **not** rewrite
hardcoded root-relative asset URLs or a hardcoded `<base href="/">`; use the
client tunnel or a dedicated hostname for those apps.

For a route with `strip_prefix` (including `app_subpath`), a request whose path
is exactly the route prefix is redirected with **HTTP 308** to `<prefix>/`
before authentication, preserving the query string. This lets
`/minio` reach `/minio/` and then the Keycloak login flow.
Routes without `strip_prefix` (for example `/assets` or `/tunnel`) are not
redirected.

## Panel services: managed and unmanaged

The optional admin panel models a service with one or more endpoints. Management
is selected per service by `image`:

* **Managed** (non-empty `image`): the panel owns Compose project and container
  `vindegis-<slug>` and can Start, Stop, Restart, Apply container and
  Delete/destroy. Apply container writes the Compose file, runs `config -q`,
  `stop <slug>`, `rm -f <slug>` and `up -d`; Stop uses `stop` and Delete uses
  `down`/destroy.
* **Unmanaged** (empty or blank `image`): no panel container. Container actions
  return **409 `not_managed`**; only endpoints, routes, tunnel and roles are
  stored. When `WEBAPP_STACK_COMPOSE_FILE` is configured and the slug matches a
  base Compose service, the record is **stack-backed** (`stack_service=true`):
  saving its environment writes a `0600` override and recreates only that
  service. The base file is not edited; `build` sections and host bind mounts are
  refused.

Every endpoint has a name (exactly one is `default`), a `kind` (http/ws/s3/tcp),
an `internal_port`, a full public prefix, its own upstream/WS/S3/access fields,
optional rate limits, `tunnel_enabled` and an optional `tunnel_name`. The default
route name is the service slug; an extra endpoint uses `<slug>-<endpoint>`.
Prefixes are globally unique, and Compose exposes the unique sorted union of
endpoint ports.

API/UI fields, apply behaviour and per-route operations are in
[`../webapp/README.md`](../webapp/README.md). Migration `0006_endpoints` creates a
default endpoint for existing services; legacy payloads with
`route`/`internal_port`/`tunnel_enabled` still update the default endpoint, and
new payloads use `endpoints` with exactly one default.

## Presets

The create form offers four presets. A preset works for managed and unmanaged
services alike (managed fills `image`, unmanaged leaves it blank); tags are resolved
through the local Docker CLI (`image inspect`, then `manifest inspect`) and fall
back to the preferred LTS tag when the registry is unreachable, never to a
non-LTS `latest`.

| Preset | Preferred image | Endpoints created |
|---|---|---|
| MinIO | `bitnamilegacy/minio:latest` (archived Bitnami MinIO 2025.5) | `/<slug>/assets` S3 signing (9000), `/<slug>/data` S3 presigned passthrough (9000), `/<slug>/service` whole-service TCP tunnel (9000), `/<slug>/console` HTTP+WebSocket with login/`app_subpath`/`strip_prefix`/bulk (9001) |
| MongoDB | `mongo:8.0` (then `8`, `7.0`, `latest`) | `/<slug>` tunnel-only TCP (27017) |
| Redis | `redis:7.4` (then `7.2`, `7`, `latest`) | `/<slug>` tunnel-only TCP (6379) |
| Elasticsearch | `docker.elastic.co/elasticsearch/elasticsearch:8.19.0` (then 8.18.8, 8.17.0, 8.16.0, 8.15.0, 8.14.3) | `/<slug>` HTTP with browser login (9200) |

The Bitnami image starts with its default entrypoint; leave `command` blank and,
if you add a volume, mount it at `/bitnami/minio/data`. Override `image` if you
use a different MinIO build. Presets appear in the create form, not as entries in
the main service list, and the same four are available for managed and unmanaged
services.

## Proxy profiles

A route selects a proxy profile with `profile` (an absent field means `default`):

* `default`: HTTP/1.0 to the upstream, response buffering **off**, request
  buffering off, nginx's 60 s default timeouts, unlimited body. Ordinary routes.
* `bulk`: HTTP/1.1, response buffering **on** so a slow client does not pin an
  upstream connection, request buffering off (uploads are not spooled to disk),
  10 s connect and 300 s (5 min) send/read timeouts, unlimited body. For large or
  long responses; needs a plain `upstream`.
* `stream`: HTTP/1.1 with `Upgrade`/`Connection` forwarding, no buffering, and
  configurable idle/send/read timeouts via `STREAM_IDLE_TIMEOUT` (default `1h`,
  preserving the previous behaviour). Websocket and long-lived plain HTTP/SSE.

A websocket-only route (no `upstream`) cannot select `bulk`; upgrades are handled
through `ws_upstream` / the `stream` profile, not `bulk`. Upstream connections are
not kept alive (runtime DNS resolution and keepalive are mutually exclusive in
open-source nginx).

### Per-route rate limits

Every route/endpoint can override the authenticated per-account bucket. Fields
are optional; an absent `rate_limit_rps` inherits `ACCOUNT_RATE_LIMIT_RPS`.

| Route field | Type | Meaning |
|---|---|---|
| `rate_limit_rps` | integer >= 0 | authenticated requests per second per verified `iss` + `sub` for this route; `0` disables the per-account bucket for the route only |
| `rate_limit_burst` | integer >= 1 | fixed-window capacity; defaults to `rate_limit_rps`, requires `rate_limit_rps`, must be >= `rate_limit_rps`, and must be absent when `rate_limit_rps=0` |

The gateway keeps the existing 1-second fixed window, so `rate_limit_burst` is
the number allowed in that window, not a smooth token-bucket size. `rps=0` does
not affect the pre-auth IP limiter (`RATE_LIMIT_RPS`/`RATE_LIMIT_BURST`) or the
stream connection caps (`STREAM_MAX_PER_IDENTITY`). `router.lua` refuses to start
on burst-without-rps or burst-lower-than-rps; `accounts.lua` enforces the
override.

## S3 signing

An `s3` route with `signing = true` (and the legacy `/assets` variables) signs
each request with SigV4 using the gateway's own credentials; client-supplied
`x-amz-*` headers such as `x-amz-acl` and `x-amz-copy-source` are removed first.
Signed request bodies are buffered so the exact bytes can be hashed: the gateway
uses the in-memory body or the spooled temp file and refuses a signed body over
**16 MiB** with JSON **413** `payload_too_large`. There is no streaming SigV4 body
hash; signature inputs are otherwise unchanged. SigV4 query parameters are
canonicalised, so multipart initiate/part/complete works (each part stays under
the 16 MiB buffer cap).

A route may set `s3.virtual_host = true`, exposed as the panel's S3 endpoint
checkbox, to use virtual-hosted addressing (`bucket.endpoint` in the Host,
`/key` upstream); path-style is the default.
Presigned URLs require path-style addressing and cannot be combined with
`virtual_host`. Virtual mode needs a DNS-compatible bucket name and a DNS
endpoint host; a TLS upstream additionally needs wildcard
DNS/certificate/SNI.

With `s3.presigned = true`, a valid MinIO presigned URL bypasses
gateway authentication (MinIO validates its signature and expiry). Signatures
are byte-sensitive, so the gateway forwards the raw request target instead of
the normalised `ngx.var.uri`; `%XX` escapes and the query string are preserved.
An `x-amz-*` request header not named in `X-Amz-SignedHeaders` is refused with
**403** `unsigned_presigned_header`, so a capability URL cannot be combined with
an unsigned `x-amz-copy-source`/ACL header. Client checksum/trailer hints
(`x-amz-checksum-*`, `x-amz-sdk-checksum-algorithm`, `x-amz-trailer`,
`x-amz-user-agent`) are stripped when they are not signed. Without
`presigned = true`, presigned queries are rejected with **400**
`presigned_unsupported`.

The default bucket-prefix mode preserves the historical contract: the URL is
signed for the endpoint host and the canonical `/<bucket>/<key>` path; the
gateway prepends the bucket to the public route remainder and sends the endpoint
`Host`. Set `s3.presigned_passthrough = true` when the public presigned URL
already contains `/<bucket>/<key>`: the gateway strips only the route prefix,
forwards the path unchanged, and presents the public `Host` the client signed.
This is the MinIO preset's `/<slug>/data` endpoint, with URLs such as
`https://gateway/<slug>/data/assets/<key>?...`; it is the mode used by the
operator's existing MinIO proxy. Presigned routes must use path-style addressing;
`virtual_host` and `presigned` cannot be combined. The S3
`Host`/`X-Forwarded-Host` contract is in [`COMPATIBILITY.md`](COMPATIBILITY.md).

On every S3 route the gateway authenticates/authorizes first and then removes
`Authorization` plus the identity headers (`X-User`, `X-Email`, `X-Roles`). A
signing route translates that verified identity into SigV4 with the gateway
credentials; a non-signing route is forwarded anonymously; a presigned URL is
the capability. In strict mode a presigned request carrying `Authorization` is
rejected with **400** `authorization_not_allowed`.

The signed path is verified against real MinIO by
[`../tests/e2e/s3/`](../tests/e2e/s3/README.md), including signed GET/PUT,
multipart, presigned and passthrough modes. Run it with `tests/e2e/s3/run.ps1`
(Windows) or `tests/e2e/s3/run.sh` (Linux/CI).

## WebSocket and stream routes

    { name = "tunnel", prefix = "/tunnel", ws_upstream = "http://tunnel:8080",
      profile = "stream", tunnel = true, roles = { "db-tunnel" },
      service_role = "svc-%s-tunnel" }

The `/tunnel` path is a tunnel envelope, not the service protocol: the tunnel
relays any TCP protocol and is not database-specific. Targets in
`TUNNEL_SERVICES` and the panel-written map must be service DNS names; host
aliases (`localhost`, `*.localhost`, `host.docker.internal`,
`gateway.docker.internal`, `host.containers.internal`,
`docker.for.mac.host.internal`, `kubernetes.docker.internal`) and IP literals are
rejected. Setting `TUNNEL_ALLOW_HOST_TARGETS=1` on both the tunnel and the panel
permits the known host-gateway aliases as an explicit `tunnel_host` on an
unmanaged endpoint; `localhost`, IP literals, metadata names and names resolving
to loopback/link-local remain refused, and each map entry still binds one
host:port. The `db-tunnel` role name is retained for compatibility.

`service_role` adds **per-service authorization**: the role pattern is
substituted with the first path segment, so `/tunnel/mongo` requires
`svc-mongo-tunnel` and `/tunnel/redis` requires `svc-redis-tunnel`, on top of
the route's base `roles`. A token allowed for one tunnel no longer reaches every
tunnel-enabled service; a request without a service segment gets **400**. The
panel exposes the same `svc-<slug>-tunnel` role for assignment. Omitting
`service_role` keeps the old single-role behaviour, but the shipped route and
standalone templates set it.

A single route can serve both transports by setting `upstream` and
`ws_upstream` on the same prefix:

    { name = "mixed", prefix = "/mixed", upstream = "http://app:8080",
      ws_upstream = "http://app:8080", strip_prefix = true,
      roles = { "app-user" } }

Plain requests use `upstream` and the route `profile` (`default` or `bulk`);
requests carrying `Upgrade: websocket` use `ws_upstream` through the stream
profile, with the same prefix stripping, authentication and cookie-Origin
checks. Leave `ws_upstream` unset to keep the route HTTP-only. A route with
`ws_upstream` is still refused at startup unless it declares roles or
`allow_all_authenticated = true`.

* `ws_upstream` receives requests carrying `Upgrade: websocket`; plain requests on
  the same prefix still go to `upstream`. A route with `ws_upstream` and no
  `upstream` answers plain requests with **426**.
* Upgrades always use the **stream profile**: HTTP/1.1, `Upgrade`/`Connection`
  forwarded, no buffering, and a configurable idle timeout
  (`STREAM_IDLE_TIMEOUT`, default `1h`). `profile = "stream"` applies the same
  profile to long-lived plain HTTP/SSE on a normal `upstream`.
* The handshake is authenticated like any other request (bearer, `auth_token`
  cookie, or OIDC session). With a **cookie** credential, an `Origin` must be
  same-origin or listed in `CORS_ALLOWED_ORIGINS`; a missing `Origin` is refused.
  Bearer-header upgrades are unaffected.
* `STREAM_MAX_PER_IDENTITY` caps concurrent streams per `sub` (or per client
address when `NO_AUTH=true`); the excess gets **429**. Accounting is released in
the log phase, so a timed-out session does not retain its slot.
* A `ws_upstream` route is **refused at startup** unless it declares `roles` or
  `allow_all_authenticated = true` (fail-closed).
* nginx has no absolute lifetime for an upgraded connection: the configured
  idle timeout (`STREAM_IDLE_TIMEOUT`, default `1h`) applies, but the server
  bridge closes tunnels after the agreed maximum age (30 min ±10%).

### Mixed HTTP and WebSocket example

A single route can serve an app and its WebSocket on one prefix. The MinIO
console preset uses:

    { name = "minio-console", prefix = "/minio/console", login = true,
      upstream = "http://minio:9001", ws_upstream = "http://minio:9001",
      strip_prefix = true, profile = "bulk",
      allow_all_authenticated = true, app_subpath = true }

Plain requests use `upstream`; `Upgrade: websocket` uses `ws_upstream` through
the stream profile. The route strips its prefix and redirects the exact prefix
to `<prefix>/` with 308. The dev stack keeps a legacy `/minio/` console record;
its wiring, Redis/MongoDB tunnel names and `NO_AUTH` override are documented in
[`../dev/README.md`](../dev/README.md).

## Observability

Every request except `/healthz` and `/metrics` is written to stdout as one JSON
object per line:

| Field | Meaning |
|---|---|
| `time` | request completion time (`$time_iso8601`) |
| `request_id` | nginx request id |
| `method` | HTTP method |
| `path` | normalised request path, **without** the query string |
| `status` | HTTP response status |
| `route` | matched route `name`, empty when no route matched |
| `sub` | verified identity subject `sub`, empty when unauthenticated |
| `via` | credential source: `jwt-header`, `jwt-cookie`, `session`, or empty |
| `profile` | effective proxy profile: `default`, `bulk`, `stream` or `s3` |
| `client_ip` | client address (after `TRUSTED_PROXIES`/real-IP processing) |
| `upstream` | upstream address, `-` when no upstream was contacted |
| `request_time` | request duration in seconds |
| `bytes_sent` | response body bytes sent to the client |

Query strings, cookies, `Authorization` headers and tokens are never logged.

`/metrics` is internal-only: loopback (`127.0.0.1`, `::1`) is allowed by
default. Set `METRICS_ALLOW_PRIVATE=true` to allow RFC 1918 sources (`10/8`,
`172.16/12`, `192.168/16`) or list additional networks in
`METRICS_ALLOW_CIDRS`; everything else is denied and wildcards are refused. Its
own access log is disabled. The allowlist sees the reverse proxy's address, so a
public proxy must explicitly deny `/metrics` at the edge instead of exposing it
through the front proxy. It returns JSON counters for the current gateway
instance (they reset when the gateway restarts):

| Counter | Meaning |
|---|---|
| `auth_failures` | authentication/authorization denials (401/403), including login callback failures |
| `jwks_refreshes` | unknown-`kid` JWKS refreshes that consumed the refresh budget |
| `active_streams` | open WebSocket/stream acquisitions, decremented in the log phase |
| `introspection_denied` | tokens rejected as inactive by Keycloak introspection |
| `introspection_errors` | introspection calls that failed before the fail-open/fail-closed decision |
| `introspection_config_errors` | introspection misconfiguration; always fails closed |
| `introspection_cache_write_failed` | shared-dict cache write failure |

## Build

From the repository root:

    docker build -t gateway .

The image listens on **8080** and runs as `nobody`; pair it with a read-only root
filesystem and the dropped capabilities:

    docker run --read-only --cap-drop=ALL \
      --tmpfs /tmp:rw,noexec,nosuid,mode=1777,size=128m \
      -p 8080:8080 -e KEYCLOAK_ISSUER=... -e KEYCLOAK_CLIENT_ID=... gateway

Cap `/tmp` (the deployment templates use 128 MiB): bulk responses can spool
there, and an uncapped tmpfs would let concurrent buffering exhaust host memory.

`/healthz` is the unauthenticated liveness endpoint used by the image healthcheck.
Base image and Lua dependencies are pinned (see `dependencies.lock`).

## Security notes and known limits

* **Revocation:** a JWT is valid until `exp` (+`JWT_LEEWAY`); a browser session is
  a stateless encrypted cookie and is not re-checked against Keycloak. Enable
  `TOKEN_INTROSPECTION` to cut the bearer window to the cache TTL; browser
  sessions and open tunnels keep their own timers. Windows and procedures are in
  [`REVOCATION.md`](REVOCATION.md).
* **Floods:** two layers. Pre-auth, `limit_req` is on by default
  (`RATE_LIMIT_RPS=50`, `RATE_LIMIT_BURST=100`) per client address on default, bulk
  and stream routes; excess gets **429** (the body is nginx's default, not the
  gateway JSON). `/healthz` is not limited, and invalid/unsigned tokens rely on
  this IP layer. After authentication, `ACCOUNT_RATE_LIMIT_RPS` (default `20`,
  `off` disables) caps each verified `iss` + `sub` + route in a 1-second fixed
  window; excess gets the gateway JSON **429** `rate_limited` with
  `Retry-After: 1`. The shared-dict key is a hash of the verified tuple, never
  the raw JWT. Per-route/endpoint `rate_limit_rps`/`rate_limit_burst` overrides
  tune or disable (`rps=0`) the authenticated bucket without changing the IP
  limiter or stream caps; they share the same 1-second fixed window. Behind a
  load balancer set `TRUSTED_PROXIES` to its CIDRs so the real address is used;
  only those peers may set forwarded headers, and do not use `0.0.0.0/0` in
  production (clients could spoof `X-Forwarded-For/Proto/Host/Port`). Unknown
  signing keys remain cheap and limited to 5 JWKS
  refreshes per 30 s, but a bad signature with a known `kid` still costs an RSA
  verification.
* **Tunnel authorization:** `db-tunnel` opens the envelope; each service also
  needs the role from `service_role` (default `svc-<service>-tunnel`). The gateway
  enforces it; the tunnel trusts the assertion header and publishes no port. See
  [`ACCESS_POLICY.md`](ACCESS_POLICY.md).
* **Paths:** routing and the upstream both see nginx's decoded, normalised path;
  `..;` segments and control characters are rejected with 400. A `%2F` in a path
  reaches the upstream as `/`.
* **Cookies:** the gateway's cookies are not forwarded upstream (`keep_cookies`).
  The CSRF guard requires a same-origin or allow-listed `Origin`/`Referer` for
  cookie-authenticated state changes; `same-site` sibling subdomains are not
  trusted unless listed.
* **https upstreams** are verified against the same CA bundle as Keycloak, with SNI.
  nginx cannot verify IP-address SANs: use host names.
* **Request framing:** nginx rejects `Content-Length` + `Transfer-Encoding` and
  duplicate `Content-Length`; the default profile sends HTTP/1.0 and the bulk
  profile lets nginx generate the HTTP/1.1 framing, so a client cannot choose the
  upstream framing. The mock suite covers inbound framing; an adversarial real
  HTTP upstream is an accepted coverage limit, not a known bypass.
* **Replicas:** rate limits, account buckets and stream caps live in per-process
  nginx/Lua state, so N replicas allow roughly N times the configured limits.
  Run a single gateway for strict limits, or enforce the aggregate limit at the
  TLS edge. `SESSION_SECRET` and `GATEWAY_TUNNEL_SECRET` must be shared; JWKS and
  tunnel maps refresh independently per replica.
* **Supply chain:** base images are pinned by digest; OPM dependencies are installed
  at exact versions and the build fails if they differ from `dependencies.lock`.
  openidc 1.9.3 and lua-resty-session 4.2.0 are pinned by upstream tag + sha256
  because OPM's index is stale. The webapp backend pins `fastapi==0.165.0` and
  `starlette==1.10.0`; `pip-audit` and `npm audit` are
  clean, and dependency/image pins are updated manually.
