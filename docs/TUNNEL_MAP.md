# Panel-managed tunnel service map

The tunnel normally reads `TUNNEL_SERVICES`. When the panel manages services, it
can also write a JSON map that the tunnel watches and applies without restarting.
This is an opt-in convenience; the tunnel still works with only
`TUNNEL_SERVICES`.

## Opting an endpoint in

Marking a service endpoint as **tunnel enabled** (API field `tunnel_enabled`,
default `false`) adds it to the map. Only endpoints of an `enabled` service that
are themselves tunnel enabled are written. The endpoint's resolved **tunnel
name** is the map key and its `internal_port` is the target port. The target host
is the service **slug**, unless an **unmanaged** endpoint uses the explicit
`tunnel_host` opt-in described in [`ACCESS_POLICY.md`](ACCESS_POLICY.md).

The resolved name is the slug for the `default` endpoint and
`<slug>-<endpoint>` for an extra endpoint; an explicit `tunnel_name` overrides
it. The panel grants `svc-<resolved-name>-tunnel`, matching the role the gateway
derives from the tunnel path. When a name stops being used (endpoint removed,
tunnel disabled or service deleted), the panel retires it: only the same service
may re-enable it, so a stale role grant cannot reach a different service.

A managed service (non-empty `image`) joins the `vindegis-services` network as
container `vindegis-<slug>` and gets the DNS name `<slug>`. An unmanaged service
has no panel container; its map entry still targets the slug, so the backing DNS
name must already exist (for example a base Compose service) or the endpoint must
use `tunnel_host`. All map targets obey the tunnel allowlist in
[`ACCESS_POLICY.md`](ACCESS_POLICY.md): service DNS names only.

## Multiport services and endpoints

One service has one or more endpoints; each endpoint owns its own
`internal_port`, public prefix, route fields, tunnel enablement and optional
`tunnel_name`. Multiport applications get one explicit endpoint, and therefore
one tunnel name, per port or surface. There are no port ranges or wildcards.

MinIO is the reference example:

| Surface | Access | Endpoint | Tunnel name |
|---|---|---|---|
| S3 API | gateway route `/minio/assets` | `default` (9000) | `minio` when tunnel enabled |
| Console | gateway route `/minio/console` | `console` (9001) | `minio-console` when tunnel enabled |

The panel can represent MinIO as one service with these two endpoints. Only
endpoints marked `tunnel_enabled` appear in the map. Legacy single-route records
are migrated by `0006_endpoints`; the second endpoint can then be added. Dev
stack names and ports are in [`../dev/README.md`](../dev/README.md).

## Map format

The backend writes `WEBAPP_TUNNEL_MAP_PATH` (default
`/tunnel-config/services.json`):

```json
{
  "version": 1,
  "services": {
    "orders-db": {"host": "orders-db", "port": 27017},
    "orders-db-console": {"host": "orders-db", "port": 9001}
  }
}
```

The write is atomic: a temporary file in the same directory is written, flushed
with `fsync`, chmod `0644`, then replaced over the target. The parent directory
is created if needed. The map contains no secrets, environment values,
credentials or user data; it contains only names and TCP addresses.

The map carries no authorization. The gateway enforces the per-endpoint role from
the request path and `service_role` pattern; an endpoint in the map is not
reachable by a token that only has `db-tunnel`. See
[`ACCESS_POLICY.md#base-tunnel-role-plus-per-endpoint-authorization`](ACCESS_POLICY.md#base-tunnel-role-plus-per-endpoint-authorization).

## Merge precedence and reload

When `TUNNEL_MAP_FILE` is unset, the tunnel uses `TUNNEL_SERVICES` unchanged.
When it is set:

1. `TUNNEL_SERVICES` entries are loaded first.
2. File entries merge over them; a file entry with the same name replaces the
   environment entry, while environment-only names stay available.
3. A missing file falls back to the environment map.
4. A malformed file is logged and the last good map stays active.
5. Deleting the file reverts to the environment map.

An asyncio task checks the file every second. A change swaps the map atomically
and logs the new service list. Existing connections are not interrupted, the
tunnel does not restart, and each WebSocket still opens one fresh TCP connection
to its target.

## The tunnel stays single-port; the client stays local

The tunnel publishes no port. The gateway reaches it over the internal network
and selects a service by the path segment after the prefix. Adding a map entry
does not add a listener or published port.

The panel only automates the server side. The local client still chooses its own
local ports and reloads its own configuration; the server never pushes a client
map or opens a port on the user's machine. See
[`../client/README.md`](../client/README.md).

## Dev stack wiring

`dev/docker-compose.yml` mounts one directory into both containers:

* backend: `WEBAPP_TUNNEL_MAP_PATH=/tunnel-config/services.json`, with
  `./runtime/tunnel` read-write;
* tunnel: `TUNNEL_MAP_FILE=/tunnel-config/services.json`, with the same directory
  read-only, attached to `vindegis-services`.

The backend rewrites the map after a successful create, update or delete, and at
startup after migrations so an existing database repopulates the file. A map
write failure is logged and does not roll back the committed service change.
