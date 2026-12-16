# Access policy

Where Vindegis allows access and where it deliberately does not. It applies to
the development stack, the standalone templates and the optional panel. The host
firewall remains the authoritative control; these rules describe what Vindegis
publishes and targets.

## Host and administration surfaces are forbidden

Vindegis must not expose host administration surfaces, directly or through a
tunnel. These are out of scope:

* SSH, RDP, FTP, SCP/SFTP, SMB, VNC and Telnet;
* the Docker socket and any other container-runtime control socket;
* host aliases such as `host.docker.internal`, `gateway.docker.internal`,
  `host.containers.internal`, `docker.for.mac.host.internal` and
  `kubernetes.docker.internal` as raw tunnel targets;
* IPv4/IPv6 literal tunnel targets, including numeric/hex singleton and CGNAT
  metadata forms.

By default the tunnel rejects host aliases (including `localhost` and
`*.localhost`) and IP literals in `TUNNEL_SERVICES` and the panel map. An
operator who needs one service on the Docker host can set
`TUNNEL_ALLOW_HOST_TARGETS=1` on the tunnel and panel and give an **unmanaged**
endpoint a `tunnel_host` from the known host-gateway aliases above. The map still
binds exactly one host:port; `localhost`, IP literals, metadata names and names
resolving to loopback/link-local stay refused. This is an explicit admin
decision, not a per-user capability.

The optional webapp mounts the Docker socket and is root-equivalent on the host.
Keep it on localhost or a private network; it is an administration surface, not
a service to expose.

HTTP, WebSocket and S3 upstreams are different: the gateway resolves `/etc/hosts`
first, so an operator-authored route may target a host alias (for example an
Elasticsearch instance on the Docker host) with normal per-route authentication,
CORS and rate limits. That is an L7 route, not the raw tunnel opt-in.

## No direct service ports

Application services do not get host port mappings. Only these are published:

* the gateway or admin panel listener, loopback-bound in the dev and standalone
  templates;
* loopback client ports opened by the local client bridge.

HTTP and S3 services are reached through gateway routes. Raw TCP services are
reached through the tunnel and a local client listener such as
`127.0.0.1:27030`. A service container must not publish a port that bypasses the
gateway or the authenticated tunnel.

## Tunnel target allowlist

Tunnel targets are service DNS names on the internal container network, in the
form `<service>:<port>`. The allowlist is the set of names in `TUNNEL_SERVICES`
and the panel-managed map, not a wildcard or port range. Unknown names return
**404**; host aliases and IP literals are refused at configuration or map load,
except for the explicit `tunnel_host` opt-in above. The map format and merge
rules are in [`TUNNEL_MAP.md`](TUNNEL_MAP.md).

## Multiport services and endpoints

The panel models one service with one or more endpoints. Each endpoint owns its
`internal_port`, full public prefix, route/access policy, tunnel enablement and
optional `tunnel_name`; exactly one endpoint is `default`. The default route and
tunnel name are the service slug; an extra endpoint uses `<slug>-<endpoint>`.

A multiport application gets one explicit endpoint, and therefore one tunnel
name, per port or surface. Port ranges and wildcards are unsupported. MinIO is
the reference example; see [`TUNNEL_MAP.md#multiport-services-and-endpoints`](TUNNEL_MAP.md#multiport-services-and-endpoints).

## Base tunnel role plus per-endpoint authorization

Two layers apply. `db-tunnel` opens the tunnel envelope (the name is historical);
each tunnel-enabled endpoint then needs the role produced by the route's
`service_role` pattern. With the default `svc-%s-tunnel`:

| Path | Required roles |
|---|---|
| `/tunnel/mongo` | `db-tunnel` and `svc-mongo-tunnel` |
| `/tunnel/redis` | `db-tunnel` and `svc-redis-tunnel` |
| `/tunnel/minio-console` | `db-tunnel` and `svc-minio-console-tunnel` |

A token for one service is refused (**403**) on another. Assign the per-service
role in Keycloak; the panel's Access page lists it. The check is enabled by
default in `routes.lua`, the standalone server route and the dev seed.
`TUNNEL_SERVICE_ROLE=off` restores the legacy single-role mode and is not
recommended.

## Databases and caches over the tunnel

MongoDB and Redis are reached as raw TCP through the tunnel, never through the
panel's `/mongodb` and `/redis` gateway routes (those are HTTP/WS panel routes,
not database wire paths). Raw clients use `/tunnel/mongo` and `/tunnel/redis`;
the dev stack wiring and local ports are in [`../dev/README.md`](../dev/README.md).

## Kafka is not supported

Kafka is unsupported through the tunnel for single-broker or multi-broker
deployments. Clients receive broker metadata and connect directly to advertised
listeners, which raw TCP tunneling does not preserve. Do not claim Kafka support
until a dedicated design handles broker metadata and advertised listeners.

## Related documents

* [`../README.md`](../README.md) - overview and topology.
* [`../dev/README.md`](../dev/README.md) - development stack and published ports.
* [`../client/README.md`](../client/README.md) - local client listeners.
* [`../tunnel/README.md`](../tunnel/README.md) - server bridge target rules.
* [`COMPATIBILITY.md`](COMPATIBILITY.md) - supported components and non-goals.
