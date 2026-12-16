# Vindegis documentation

Vindegis is a self-hosted zero-trust service gateway. One
OpenResty gateway adds OIDC/Keycloak login, identity headers and role-based
access to HTTP, S3 and WebSocket routes; a tunnel and local client expose raw
TCP services to unmodified clients. The admin panel is optional.

## Start here

- [What Vindegis is and how a request is authenticated](../README.md#how-authentication-works)
- [Deployment topology](../README.md#deployment-topology)
- [Installation](../README.md#installation-methods)
- [Component and version compatibility](COMPATIBILITY.md)
- [Access and exposure policy](ACCESS_POLICY.md)
- [Revocation windows and procedures](REVOCATION.md)

## Install and deploy

- [Installation overview](../README.md#installation-methods)
- [Development stack](../dev/README.md)
- [Standalone gateway only](../deploy/standalone/README.md#quickstart-gateway-only)
- [Standalone gateway + tunnel](../deploy/standalone/README.md#quickstart-raw-tcp-through-the-server-tunnel)
- [Keycloak bootstrap without the panel](../deploy/standalone/keycloak/README.md)
- [Local client bridge](../client/README.md)
- [Admin panel](../webapp/README.md)
- [Direct OpenResty](../deploy/standalone/README.md#direct-openresty)

## Configure

- [Gateway environment variables](CONFIGURATION.md#gateway-environment-variables)
- [Tunnel environment](../tunnel/README.md#environment)
- [Client configuration](../client/README.md#configuration)
- [Panel configuration](../webapp/README.md)
- [Routes, profiles, S3 and WebSockets](CONFIGURATION.md#adding-a-service)
- [Panel route ownership](ROUTE_OWNERSHIP.md)
- [Panel-managed tunnel service map](TUNNEL_MAP.md)

## Operate

- [Runbooks index](runbooks/README.md)
- [TLS edge and trusted proxies](runbooks/TLS_EDGE.md)
- [Backup and restore](runbooks/BACKUP_RESTORE.md)
- [Upgrades and rollback](runbooks/UPGRADES.md)
- [Secret rotation](runbooks/SECRET_ROTATION.md)
- [Running without the panel](runbooks/NO_PANEL.md)
- [Keycloak UI guide: Other Realm → Vindegis brokering](runbooks/KEYCLOAK_BROKERING_UI.md)
- [Revocation and incident response](REVOCATION.md)

## Security

- [Security notes and known limits](CONFIGURATION.md#security-notes-and-known-limits)
- [Access and exposure policy](ACCESS_POLICY.md)
- [Revocation windows](REVOCATION.md)
- [Secret rotation](runbooks/SECRET_ROTATION.md)

## Known limitations

- Kafka, host administration surfaces and direct service ports are unsupported;
  see [Access policy](ACCESS_POLICY.md) and
  [compatibility non-goals](COMPATIBILITY.md#non-goals).
- Signed S3 bodies are capped at 16 MiB, and rate-limit/stream counters are per
  gateway process. See [security notes](CONFIGURATION.md#security-notes-and-known-limits).
- Browser OIDC sessions are not re-checked per request; enable
  `TOKEN_INTROSPECTION` for the bearer-token window. See [Revocation](REVOCATION.md).
- Use one release line for every component; mixed versions are unsupported.
- The panel mounts the Docker socket and is root-equivalent; keep it private.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `401 invalid_token` / `token_expired` | Wrong issuer, audience or client; expired token | Check `KEYCLOAK_ISSUER`, `JWT_AUDIENCE`, `KEYCLOAK_CLIENT_ID`; refresh the token |
| `401 token_inactive` | Keycloak introspection reports the user disabled/revoked | Re-enable the user or wait for token expiry; see [REVOCATION.md](REVOCATION.md) |
| `403 forbidden` | Missing realm/client role | Add the route's `roles`/`write_roles` to the user |
| `404 not_found` | No route matches the path segment prefix | Check the route `prefix` and longest-prefix order |
| `413` on signed S3 | Body exceeds the 16 MiB signed-body cap | Use presigned URLs for larger uploads |
| `429` | Per-account rate limit | Raise `RATE_LIMIT_RPS`/`RATE_LIMIT_BURST` or the route override |
| `409 route_ownership_conflict` | Panel and standalone routes share a name | Rename one route; see [ROUTE_OWNERSHIP.md](ROUTE_OWNERSHIP.md) |
| `409 version_conflict` (panel API) | Stale service `version` | Reload the service and retry |
| Startup refuses to boot | Missing/short secret, `NO_AUTH`, wildcard CORS/trusted proxies, or a tunnel route without `service_role` | Read the startup error; see [Access policy](ACCESS_POLICY.md) |
| `/metrics` returns 404/403 | Source is not loopback | Set `METRICS_ALLOW_PRIVATE=true` or `METRICS_ALLOW_CIDRS`; never expose it publicly |

## Development and testing

- [Development stack](../dev/README.md)
- [Gateway integration tests](../tests/README.md)
- [Local topology matrix](../tests/topology/README.md)
- [Signed S3 end-to-end](../tests/e2e/s3/README.md)
- [Motor/MongoDB end-to-end](../tests/e2e/motor/README.md)
- [Client changelog](../client/CHANGELOG.md)

## Compatibility

The supported 0.1.0 combination, identifiers and the cross-component contract
are in [COMPATIBILITY.md](COMPATIBILITY.md). Use one release line everywhere.
