# Standalone deployments (the webapp is optional)

These templates run the gateway, the server-side tunnel, the local client bridge
and, in the all-in-one compose, the admin panel. Keycloak/OIDC is external; raw
TCP services and HTTP/S3 upstreams are whatever you already run.

| Mode | Directory | Starts | Does not start |
|---|---|---|---|
| Gateway only | `gateway-only/` | gateway | webapp, database, tunnel, client |
| Gateway + tunnel | `server/` | gateway, tunnel | webapp, client |
| Gateway + tunnel + client | `server/` plus `client/` | gateway, tunnel, client | webapp |
| Gateway + tunnel + panel | `server/serverside-aio-compose.yml` | gateway, tunnel, webapp backend + SPA | Keycloak, client |
| Full stack (development) | `dev/docker-compose.yml` (`NO_AUTH=true`) | gateway, tunnel, panel, Keycloak, MinIO, Elasticsearch, MongoDB | client |

The client is optional: any WebSocket-capable TCP bridge can replace it. The
development stack is documented in [`../../dev/README.md`](../../dev/README.md).

## External prerequisites

* A **Keycloak/OIDC realm** whose issuer URL matches `KEYCLOAK_ISSUER`.
* A **client id** (`KEYCLOAK_CLIENT_ID`); confidential clients may also need
  `KEYCLOAK_CLIENT_SECRET`.
* **JWKS reachability** from the gateway to the issuer; mount a private CA into
  the image trust store if needed.
* **Roles**: `app-user` for the HTTP example route; `db-tunnel` plus
  `svc-<service>-tunnel` for each tunnel service and client-bridge user.
* A generated **`SESSION_SECRET`** (`openssl rand -hex 32`), shared by every
  gateway replica.
* **TLS at the edge.** The templates publish the gateway on `127.0.0.1:8080`;
  terminate HTTPS in front and keep `COOKIE_SECURE=true`.
* A correct **`JWT_AUDIENCE`**: it must contain the API client's `azp` and/or an
  `aud` present in the token.

The gateway and tunnel fail closed: a missing required variable, route or secret
stops startup with a clear message. The component versions, matrix and contract
are in [`docs/COMPATIBILITY.md`](../../docs/COMPATIBILITY.md).

## Keycloak bootstrap

The realm, roles, clients and a working user can be created without the admin
console or the webapp: [`keycloak/bootstrap.py`](keycloak/bootstrap.py) drives
the Keycloak Admin API, and [`keycloak/README.md`](keycloak/README.md) documents
the invocations, environment variables and resulting values. It is idempotent
and never prints passwords or tokens. It is not a substitute for production
identity governance.

## Quickstart: gateway only

Run these commands from the repository root. Compose loads the `.env` next to
the compose file, so `up` does not need `--env-file`.

1. Copy and edit the environment file, then generate a real session secret:

       cp deploy/standalone/gateway-only/.env.example \
          deploy/standalone/gateway-only/.env
       # edit KEYCLOAK_ISSUER, KEYCLOAK_CLIENT_ID, JWT_AUDIENCE
       # replace SESSION_SECRET with: openssl rand -hex 32

2. Edit `deploy/standalone/gateway-only/routes.json`. The shipped route sends
   `/app` to `http://app:8080` and requires `app-user`. Add the upstream to the
   compose network or change it to a reachable `host:port`. Route fields are in
   [`docs/CONFIGURATION.md#adding-a-service`](../../docs/CONFIGURATION.md#adding-a-service).

3. In Keycloak, create and assign `app-user`, and make sure the token's
   `azp`/`aud` matches `JWT_AUDIENCE`. The bootstrap script can create the realm,
   role, clients and user for you.

4. Start the gateway:

       docker compose -f deploy/standalone/gateway-only/compose.yaml up -d --build

5. Call it through the TLS proxy, or directly at `127.0.0.1:8080` for a local
   test:

       curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8080/app/

No webapp, tunnel, client or database container is created. Raw TCP needs the
tunnel; gateway-only cannot serve it.

## Quickstart: raw TCP through the server tunnel

Also from the repository root.

1. Copy and edit the server environment file. Make `GATEWAY_TUNNEL_SECRET`
   identical for gateway and tunnel, and keep `GATEWAY_UPSTREAM_SECRET` separate:

       cp deploy/standalone/server/.env.example deploy/standalone/server/.env
       # edit Keycloak values, SESSION_SECRET, GATEWAY_UPSTREAM_SECRET,
       # GATEWAY_TUNNEL_SECRET

2. Point `TUNNEL_SERVICES` at a server-side target, for example
   `mongo=mongodb:27017`. Targets must be service DNS names on the server
   compose network; host aliases and IP literals are rejected. The name before
   `=` is the URL segment. See
   [`docs/ACCESS_POLICY.md`](../../docs/ACCESS_POLICY.md).

3. Start gateway plus tunnel. The tunnel publishes no port and the gateway waits
   for its health check:

       docker compose -f deploy/standalone/server/compose.yaml up -d --build

4. Choose one way to reach it:

   * **No local client:** run a WebSocket-capable TCP bridge (for example
     `websocat`) on the machine that needs the service. It must listen locally,
     connect to `wss://<gateway>/tunnel/<service>`, and send
     `Authorization: Bearer <token>` on the handshake. The token needs
     `db-tunnel` and the service role (`svc-mongo-tunnel` for `/tunnel/mongo`).
     The path is the tunnel envelope, not the service protocol.
   * **With the local client:** copy `deploy/standalone/client/.env.example` to
     `.env`, set `GATEWAY_WS_URL=wss://<gateway>/tunnel`, the token endpoint,
     client id and credentials, then on the user machine run:

         docker compose -f deploy/standalone/client/compose.yaml up -d --build

     Connect an unmodified TCP client to `127.0.0.1:27017` (adjust
     `LOCAL_PORT`/`TUNNEL_SERVICES` together), for example
     `mongosh --port 27017` or a Motor URI
     `mongodb://127.0.0.1:27017/?directConnection=true`.

     For HTTP/WS routes, add `GATEWAY_HTTP_URL` and
     `HTTP_SERVICES=elasticsearch=9200=/elasticsearch`, publish the same loopback
     port, and set `TUNNEL_SERVICES=` for a tunnel-free setup.

The client bridge needs a user with `db-tunnel` plus the role for each service it
opens. The Keycloak client must enable the selected flow: Standard Flow with PKCE
for loopback login, Device Authorization Grant for headless/container MFA, or,
only for a non-MFA legacy realm, Direct Access Grants with
`ALLOW_PASSWORD_GRANT=1`. The container template defaults to `USE_DEVICE_CODE=1`,
which prints a verification URL/code and performs password + MFA in the browser.
The `.env` can instead provide `CLIENT_USERNAME`/`CLIENT_PASSWORD` with
`ALLOW_PASSWORD_GRANT=1` or a pre-issued `REFRESH_TOKEN`; the `CLIENT_*` names
avoid an ambient host `USERNAME`/`PASSWORD`. Loopback PKCE
(`USE_LOOPBACK_PKCE=1`) is for running the client package directly on the
desktop. Credentials in the environment are visible to `docker inspect`; protect
the env file. The bridge never logs tokens. Full client options are in
[`client/README.md`](../../client/README.md).

## Quickstart: gateway + tunnel + panel (all-in-one)

The server template plus the admin panel. Keycloak remains external. The panel
manages routes, the tunnel map and managed services over the Docker socket.

1. Create the shared network and env file:

       docker network create vindegis-services   # once
       cp deploy/standalone/server/.env.example deploy/standalone/server/.env
       # edit gateway + panel values, replace every placeholder secret
       # set DOCKER_SOCKET_GID to: stat -c %g /var/run/docker.sock

   The network is declared as `external` and shared with panel-managed service
   stacks, so it must exist before `up`. If you use `sudo docker compose`, use
   `sudo docker network create` too, and make sure `WEBAPP_SERVICE_NETWORK`
   (default `vindegis-services`) names it.

   The panel refuses to start when it cannot reach Docker through
   `DOCKER_SOCKET_GID`, instead of reporting healthy while apply/deploy fail.
   The init service keeps `runtime/gateway` at `0750`; the panel writes
   `routes.json` as `0640` (group `10001`), which the gateway reads through a
   supplementary group.

   To enable Services > **Download client compose**, set
   `WEBAPP_CLIENT_GATEWAY_WS_URL` to the public `wss://` tunnel URL and
   `WEBAPP_CLIENT_KEYCLOAK_ID` to the public bridge client;
   `WEBAPP_CLIENT_TOKEN_URL` defaults to the public issuer's token endpoint. The
   generated compose lists the routes and tunnel services the signed-in user's
   roles allow and contains no credentials. The HTTP base is derived from the
   tunnel URL (`wss` -> `https`, `/tunnel` removed).

2. In Keycloak, create the panel clients and an admin user:
   * public client `vindegis-admin` with Standard Flow + S256 PKCE and the
     panel redirect URI (`APP_AUTH_REDIRECT_URI`);
   * confidential client `vindegis-admin-service` with a service account and the
     `realm-management` roles `view-users`, `query-users`, `manage-users`,
     `view-realm`, `manage-realm`;
   * a user with the realm role `vindegis-admin`.

   `bootstrap.py` creates the gateway/CLI clients and route roles, not these
   panel clients.

3. Build and start:

       docker compose --env-file deploy/standalone/server/.env \
         -f deploy/standalone/server/serverside-aio-compose.yml config --quiet
       docker compose -f deploy/standalone/server/serverside-aio-compose.yml up -d --build

   The one-shot `init` service creates `data/`, `services/` and `runtime/`, gives
   them to UID 10001, and seeds `runtime/gateway/routes.json` from `routes.json`
   when missing.

4. Open the panel at `http://127.0.0.1:8090/vindegis/` (behind TLS/VPN) and the
   gateway at `http://127.0.0.1:8080` (behind the TLS edge). Keep the panel off
   public interfaces: it mounts the Docker socket.

The panel's `WEBAPP_SERVICE_NETWORK` must name the same external network the
gateway and tunnel join. `TUNNEL_SERVICES` remains the static fallback;
panel-written entries merge over it. Do not run this stack with
`dev/docker-compose.yml`: both use the container name `vindegis-gateway` and
ports 8080/8090.

If an edge or WAF returns 403 for Keycloak GETs, set the matching User-Agent:
`WEBAPP_KEYCLOAK_USER_AGENT` for the panel, `KEYCLOAK_USER_AGENT` for the gateway
(login failing with `JSON decoding failed` means the token endpoint returned
HTML), or the client's `USER_AGENT`. Alternatively point `KEYCLOAK_ISSUER` at an
internal URL and use `KEYCLOAK_PUBLIC_ISSUER` plus the public authorization/end-
session endpoints for browser redirects.

To proxy a service on the Docker host, use
`http://host.docker.internal:<port>`; the AIO maps it to `host-gateway`. Bind the
service to `0.0.0.0` or the bridge IP (not `127.0.0.1`) and firewall it to the
Docker subnets. Route upstreams resolve `/etc/hosts` first, then DNS (reload after
changing the hosts file). The raw tunnel is stricter: to reach one host service,
set `TUNNEL_ALLOW_HOST_TARGETS=1` (tunnel and panel) and give an unmanaged
endpoint a `tunnel_host`; it still binds one port and the host firewall remains
authoritative.

If the edge publishes the gateway under a stripped path prefix, set
`GATEWAY_BASE_PATH=/proxy-gateway`; see
[`docs/runbooks/TLS_EDGE.md`](../../docs/runbooks/TLS_EDGE.md).

## Direct OpenResty

The gateway container is optional. A direct OpenResty install uses the same
`nginx.conf`, `lua/gateway` modules, route file and environment contract, with
the same TLS, Keycloak, `SESSION_SECRET` and route requirements. It must provide
the generated include files that `entrypoint.sh` normally writes, including
`/tmp/gateway-trusted-proxies.conf`:

    geo $realip_remote_addr $gw_trusted_proxy { default 0; <trusted CIDRs> 1; }

Without it nginx fails to start. It must also provide
`/tmp/gateway-stream-timeout.conf` (or equivalent `proxy_send_timeout` and
`proxy_read_timeout` settings in `@gw_stream`), generated from
`STREAM_IDLE_TIMEOUT`. The other includes are the resolver, real-IP, rate-limit
zone/params and worker-process files. There is no packaged direct-install bundle:
build the image or copy the files from the repository.

## Version compatibility

Use the same release line for gateway, tunnel, client and panel. The matrix,
runtime versions, environment contract and verification commands are in
[`docs/COMPATIBILITY.md`](../../docs/COMPATIBILITY.md).

## Validate templates without starting anything

From the repository root, for example:

    docker compose --env-file deploy/standalone/gateway-only/.env.example \
      -f deploy/standalone/gateway-only/compose.yaml config --quiet

    docker compose --env-file deploy/standalone/server/.env.example \
      -f deploy/standalone/server/serverside-aio-compose.yml config --quiet

`config --quiet` only parses, interpolates and validates. Required values use
`${VAR:?...}`, so an empty example value is a validation failure by design.
