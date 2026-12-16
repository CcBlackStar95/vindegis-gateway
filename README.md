# Vindegis

<p align="center">
  <img src="branding/vindegis/vindegis-lockup-compact.svg" alt="Vindegis" width="280" height="252" />
</p>

Say it **vin - deh - jis** — /vɪnˈdɛdʒɪs/ — which rhymes, more or less, with *in hedges*.
Three syllables, stress in the middle, no silent letters. Not *vin-dee-jis*, not *vin-day-gis*.

**Zero-trust service gateway.** *The shield at the crossing.*

Vindegis is *Vindomis* + *aegis*:

- **Vindomis** — a lost Roman settlement, believed to lie at Neatham in Hampshire,
  built where two roads crossed: Winchester towards London, and Chichester up to
  Silchester. A place whose whole job was deciding which traffic went where. 
- **Aegis** — Greek αἰγίς, the shield of Zeus and later of Athena, borrowed into
  Latin as *aegis*. Latin's ordinary word for a shield is *scutum*; *aegis* is a
  specific loan word, not a general synonym for "shield".

Vindegis is an authenticating reverse proxy that puts the same
OIDC/Keycloak login, identity headers, role checks, CORS and rate limits in
front of HTTP services, S3-compatible bucket resources, WebSockets and raw TCP
services. It is a single OpenResty/Lua image with an optional admin panel and an
optional local client for unmodified TCP tools.

> Package, image and Keycloak identifiers use the `vindegis` /
> `vindegis-` prefix; see [`docs/COMPATIBILITY.md`](docs/COMPATIBILITY.md).

## Why Vindegis

- **One auth model everywhere.** Bearer JWT, `auth_token` cookie and OIDC
  browser sessions all resolve to the same verified identity.
- **HTTP, S3 and WebSocket.** Use one gateway for web apps, WebSockets and
  bucket resources. The optional local client maps HTTP/WS routes over HTTPS
  with the bearer token, and raw TCP services over WSS through the tunnel —
  without a VPN or inbound port on the developer machine.
- **Per-route authorization.** Every route can require roles, and every tunnel
  service can require its own `svc-<service>-tunnel` role.
- **Secure defaults.** Strict startup refuses `NO_AUTH`, wildcard CORS, open
  trusted proxies, placeholder secrets and tunnel routes without a separate
  secret.
- **Optional panel.** Create services, endpoints, routes, roles and presets from
  a UI; administer the gateway Keycloak realm's users, groups and service
  roles; open the first HTTP route from a service row; and download a client
  compose for the signed-in account. Or run gateway-only with hand-written
  routes.
- **S3-aware.** Proxy bucket resources through JWT → SigV4 translation: the
  gateway verifies the caller, then signs the upstream request with its own
  bucket credentials. Presigned path-style URLs, the MinIO preset's
  `/<slug>/data` passthrough route, virtual-hosted addressing for signed
  traffic, and a 16 MiB signed-body cap are supported.

## Deployment topology

    user machine                    server (trusted network)
    Compass/mongosh                 gateway          tunnel         mongod
       │ 127.0.0.1:27030              │                │              │
       └── tcp ──► client ── wss ────►│── ws ─────────►│── tcp ──────►│
                   (outbound only)   (public, 443)   (internal)

    HTTP apps / S3 buckets:  browser/app ── https ──► gateway ── http ──► service

The **gateway** is the only publicly exposed component. The **tunnel** runs next
to internal TCP services and publishes no port. The **client** listens only on
loopback and needs outbound `wss` for raw TCP tunnels and `https` for HTTP/WS
routes. HTTP services and S3 are reached through gateway routes; raw TCP
services use the tunnel envelope because they do not speak WebSocket, while the
client's HTTP/WS listeners act as a local authenticated reverse proxy. For
example, `127.0.0.1:9200` can forward to the gateway's `/elasticsearch` route
over HTTPS with the current bearer token, while `127.0.0.1:9201` can tunnel the
same service over WSS.

## Quick start

Try the full development stack (gateway, Keycloak, MongoDB, tunnel and panel)
with one command:

```bash
docker compose -f dev/docker-compose.yml up -d --build
```

| Endpoint | URL |
|---|---|
| Panel | `http://127.0.0.1:8090/vindegis/` |
| API docs | `http://127.0.0.1:8000/api/docs` |
| Keycloak | `http://127.0.0.1:8081` |
| Gateway | `http://127.0.0.1:8080` |

Seeded dev users are `admin/admin`, `operator/operator`, `viewer/viewer` and
`dev/dev`; never reuse them. The base stack runs the gateway with `NO_AUTH=true`
for local use only. See [`dev/README.md`](dev/README.md) for routes, sessions and
smoke checks.

## Installation methods

Pick the smallest topology that covers your services. Every method uses the same
gateway image and route contract; the panel and client are optional.

| Method | What runs | Use when | Start here |
|---|---|---|---|
| Development stack | gateway, Keycloak, MongoDB, tunnel, panel and sample upstreams | trying it out or developing | [`dev/README.md`](dev/README.md) |
| Gateway only | gateway | HTTP/S3/WebSocket behind an existing OIDC provider | [gateway-only quickstart](deploy/standalone/README.md#quickstart-gateway-only) |
| Gateway + tunnel | gateway + tunnel | raw TCP over WebSocket | [server quickstart](deploy/standalone/README.md#quickstart-raw-tcp-through-the-server-tunnel) |
| Local client bridge | client | unmodified TCP tools or local HTTP/WS clients on your machine | [`client/README.md`](client/README.md) |
| Admin panel | panel backend + frontend | create/deploy services, routes, roles, users and groups from a UI | [`webapp/README.md`](webapp/README.md) |
| Direct OpenResty | gateway without a container | an existing OpenResty fleet | [Direct OpenResty](deploy/standalone/README.md#direct-openresty) |

Common prerequisites: Docker Engine/Compose v2; a Keycloak realm (the dev image
is Keycloak 26.4) or any OIDC provider; a 32-byte hex `SESSION_SECRET`; and, for
tunnel routes, a `GATEWAY_TUNNEL_SECRET` distinct from
`GATEWAY_UPSTREAM_SECRET`. Standalone Compose templates are in
[`deploy/standalone/`](deploy/standalone/README.md); create the realm without the
panel with the [Keycloak bootstrap script](deploy/standalone/keycloak/README.md).

## Presets

The create form offers MinIO, MongoDB, Redis and Elasticsearch presets. A preset
fills the image for a managed service and leaves it blank for an unmanaged one.
Tunnel names and roles follow the endpoint convention: the default endpoint uses
the slug and `svc-<slug>-tunnel`; an extra endpoint uses
`<slug>-<endpoint>` and `svc-<slug>-<endpoint>-tunnel`. Image tags, endpoints and
the LTS fallback are listed in
[`docs/CONFIGURATION.md#presets`](docs/CONFIGURATION.md#presets).

## How authentication works

| # | Credential | Result |
|---|---|---|
| 1 | `Authorization: Bearer <jwt>` | verified; if invalid → **401** (authoritative, no fallback) |
| 2 | cookie `auth_token=<jwt>` | same verification; if invalid and the route has `login = true`, falls through to 3 |
| 3 | OIDC session cookie (`login = true` routes only) | browser navigation without a session → redirect to Keycloak; anything else → **401 JSON**, never an HTML page |

After a successful check the upstream receives `X-User`, `X-Email` and
`X-Roles` (client-supplied values are removed first). JWT verification checks the
signature via JWKS, `exp`/`nbf` with `JWT_LEEWAY`, the required `typ=Bearer`, a
non-empty `sub`, no comma in role names, and the audience. Authentication is not
authorization: routes can require any of their `roles`/`write_roles`.

S3 routes use the same identity: a signing route strips the client
`Authorization` and identity headers and re-signs with SigV4 using the gateway's
bucket credentials; a presigned route accepts MinIO capability URLs instead.
Signing, virtual-hosted addressing and presigned passthrough are documented in
[`docs/CONFIGURATION.md#s3-signing`](docs/CONFIGURATION.md#s3-signing).

One Keycloak realm serves the gateway, panel and client. The panel administers
that realm's users, service roles, groups and memberships; brokered OIDC/SAML
identities and LDAP federation are covered in
[`docs/runbooks/KEYCLOAK_FEDERATION.md`](docs/runbooks/KEYCLOAK_FEDERATION.md).

Environment variables, route fields, profiles and limits live in
[`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

## Documentation

| Topic | Read |
|---|---|
| Documentation index | [`docs/README.md`](docs/README.md) |
| All configuration and route fields | [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) |
| Versions and cross-component contract | [`docs/COMPATIBILITY.md`](docs/COMPATIBILITY.md) |
| Exposure and access policy | [`docs/ACCESS_POLICY.md`](docs/ACCESS_POLICY.md) |
| Revocation windows | [`docs/REVOCATION.md`](docs/REVOCATION.md) |
| Panel route ownership | [`docs/ROUTE_OWNERSHIP.md`](docs/ROUTE_OWNERSHIP.md) |
| Panel tunnel map | [`docs/TUNNEL_MAP.md`](docs/TUNNEL_MAP.md) |
| Operator runbooks | [`docs/runbooks/`](docs/runbooks/README.md) |
| Keycloak federation and panel administration | [`docs/runbooks/KEYCLOAK_FEDERATION.md`](docs/runbooks/KEYCLOAK_FEDERATION.md) |
| Keycloak UI guide: Other Realm → Vindegis brokering | [`docs/runbooks/KEYCLOAK_BROKERING_UI.md`](docs/runbooks/KEYCLOAK_BROKERING_UI.md) |
| Tunnel server | [`tunnel/README.md`](tunnel/README.md) |
| Local client | [`client/README.md`](client/README.md) |
| Admin panel | [`webapp/README.md`](webapp/README.md) |

## Tests

```bash
# Gateway integration suite (builds the image, starts mocks, runs, cleans up)
.\tests\run.ps1        # Windows
tests/run.sh           # Linux/CI

# Component unit suites
python -m unittest discover -s client/tests -v
python -m unittest discover -s tunnel/tests -v

# Real services
.\tests\e2e\s3\run.ps1      # signed S3 against a real object store
.\tests\e2e\motor\run.ps1   # client -> gateway -> tunnel -> mongod
.\tests\topology\run.ps1
```

CI runs the gateway suite in default and hardened modes, the real S3 and Motor
harnesses, client/tunnel/backend tests, the frontend build and unit check, image
builds, Compose validation and dependency audits. The Playwright UI suite runs
from its own manual workflow. See [`tests/README.md`](tests/README.md) and
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Security

The **webapp is a root-equivalent admin console**: it mounts the Docker socket,
so anyone with panel admin access can control containers on the host. Keep it on
localhost or a private network. The gateway is the only component that should be
publicly exposed; the tunnel and service containers get no host ports. Proxying
host administration surfaces (SSH, RDP, SMB, VNC, …) is out of scope.

Set `GATEWAY_STRICT_STARTUP=true` in production; it refuses the development-only
switches and weak secrets. See [`docs/ACCESS_POLICY.md`](docs/ACCESS_POLICY.md)
and [`docs/CONFIGURATION.md#security-notes-and-known-limits`](docs/CONFIGURATION.md#security-notes-and-known-limits).

## License

Apache-2.0. See [`LICENSE`](LICENSE).
