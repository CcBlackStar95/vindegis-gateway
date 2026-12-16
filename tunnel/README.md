# Tunnel (server bridge)

The tunnel is the server-side half of the raw-TCP transport. It accepts
authenticated WebSocket connections from the gateway and relays bytes to a
configured `host:port` service. It never authenticates users: the gateway does
that and asserts the result. Cross-component versions are in
[`docs/COMPATIBILITY.md`](../docs/COMPATIBILITY.md).

## Security model

* **No public port.** The tunnel must not publish a host port. It listens only on
  the compose network; the gateway is the only expected caller. Bind or publish
  to loopback only for a local test.
* **Assertion header.** Every connection except `/healthz` must carry
  `X-Gateway-Secret` equal to `GATEWAY_TUNNEL_SECRET` (constant-time compare).
  `GATEWAY_TUNNEL_SECRET_PREVIOUS` is accepted during a rotation overlap. The
  upstream secret is accepted only when `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL=true`
  and no tunnel secret is set. A missing or wrong value gets **403**. The gateway
  sends its tunnel secret only on tunnel routes.
* **Service map.** The first path segment after the prefix selects a target;
  unknown services get **404**. The map is configuration, not user input, and
  contains no credentials. Set `TUNNEL_MAP_FILE` to let the panel maintain part
  of the map.
* **Service DNS targets only.** Targets must be service DNS names on the
  container network. Host aliases, metadata names, embedded-IP aliases and
  IPv4/IPv6 literals are rejected at startup or map load, as are names resolving
  to loopback/link-local/metadata. The target is resolved once at
  connect time and pinned. Private service addresses remain allowed. See
  [`docs/ACCESS_POLICY.md`](../docs/ACCESS_POLICY.md).
* **Identity.** `X-User` (set by the gateway) keys the per-identity cap;
  otherwise the first `X-Forwarded-For` address or the peer address is used.
* **Roles stay at the gateway.** The gateway requires `db-tunnel` plus the role
  from `service_role` for the selected path. The tunnel trusts the assertion
  header and does not parse `X-Roles`.
* **Maximum age.** Each connection is closed with WebSocket 1001 after
  `TUNNEL_MAX_AGE` seconds, jittered by ±10%; `0` disables the close.
* **Per-identity cap.** At most `TUNNEL_MAX_PER_IDENTITY` concurrent tunnels per
  identity; excess gets **429**. `0` disables the cap.
* **Framing.** Binary frames are relayed unchanged; text frames are rejected with
  **1003**. One WebSocket message maps to one chunk.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `GATEWAY_TUNNEL_SECRET` | – | **required**; expected `X-Gateway-Secret` value |
| `GATEWAY_TUNNEL_SECRET_PREVIOUS` | unset | optional comma-separated previous values accepted during rotation |
| `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL` | `false` | legacy: accept `GATEWAY_UPSTREAM_SECRET` when no tunnel secret is set; logs a warning |
| `TUNNEL_SERVICES` | `mongo=mongodb:27017` | comma-separated `service=host:port` targets |
| `TUNNEL_MAP_FILE` | unset | optional JSON map watched every second; entries merge over `TUNNEL_SERVICES` |
| `TUNNEL_ALLOW_HOST_TARGETS` | `false` | allow the explicit single-port `tunnel_host` opt-in for known host-gateway aliases |
| `TUNNEL_PATH_PREFIX` | `/tunnel` | prefix before `/<service>` |
| `TUNNEL_MAX_AGE` | `1800` | seconds before a connection is closed (1001), ±10% jitter; `0` disables |
| `TUNNEL_ENFORCE_TOKEN_EXP` | `true` in strict mode | cap the stream at the gateway-verified `X-Token-Exp` (plus 10 s grace); effective age is `min(TUNNEL_MAX_AGE, exp - now)` |
| `TUNNEL_MAX_PER_IDENTITY` | `10` | concurrent connections per identity; `0` disables |
| `TUNNEL_MAX_FRAME_BYTES` | `67108864` | largest accepted WebSocket message; a larger frame closes the stream |
| `PORT` | `8080` | listen port inside the container |
| `LOG_LEVEL` | `INFO` | Python logging level |

Paths: the canonical path is `/tunnel`, and the tunnel accepts
`/<prefix>/<service>`, for example `/tunnel/mongo`. The path is a tunnel
envelope, not the service protocol. The default gateway route
(`deploy/standalone/server/routes.json`) sends `/tunnel` to
`http://tunnel:8080` with `profile: "stream"` and role `db-tunnel` (historical
name).

## Dynamic service map

`TUNNEL_MAP_FILE` points at the JSON file written by the panel:
`{"version": 1, "services": {"<name>": {"host": "<host>", "port": <port>}}}`.
File entries merge over `TUNNEL_SERVICES`; a missing file uses the environment
map, an invalid file keeps the last good map, and deleting the file reverts.
Each host uses the same service-DNS-only rule. The file is polled every second,
so adding or removing a service does not restart the tunnel or change its
listening port. The map contains no secrets. See
[`docs/TUNNEL_MAP.md`](../docs/TUNNEL_MAP.md) for panel flow, endpoint names and
dev wiring.

The local client still chooses its own ports and reloads its own configuration;
this file is server-side only. Every service gets one explicit name per port or
surface; ranges and wildcards are unsupported. See
[`docs/ACCESS_POLICY.md`](../docs/ACCESS_POLICY.md).

## Health

`GET /healthz` answers `200 ok` without the assertion header. It is a process
liveness check, not a deep check of the targets. The image declares a Docker
`HEALTHCHECK` against it.

## Build and run

    docker build -t vindegis-tunnel tunnel/

Production: use the server template, which supplies the secret, service map and
hardening and publishes no tunnel port:

    cp deploy/standalone/server/.env.example deploy/standalone/server/.env
    # edit deploy/standalone/server/.env
    docker compose -f deploy/standalone/server/compose.yaml up -d --build

See [`deploy/standalone/server`](../deploy/standalone/server) and
[`deploy/standalone/README.md`](../deploy/standalone/README.md) for the full
gateway + tunnel setup.

Local inspection only (never expose this on a shared host):

    docker run --rm -p 127.0.0.1:8080:8080 \
      --network vindegis-services \
      -e GATEWAY_TUNNEL_SECRET=local-test-secret \
      -e TUNNEL_SERVICES=mongo=mongodb:27017 \
      vindegis-tunnel

The target must be a service DNS name resolvable inside the container, for
example `mongodb` on that Docker network. Host aliases and IP literals are
rejected, so a tunnel cannot be pointed at services on the Docker host.
