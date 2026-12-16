# Operator runbooks

These runbooks cover the supported deployment modes without assuming the webapp
is present. They are written for the current 0.1.x line and the templates under
`deploy/standalone/`.

| Runbook | Use it when |
|---|---|
| [`TLS_EDGE.md`](TLS_EDGE.md) | the gateway listens on plain HTTP behind an Apache/nginx TLS edge or load balancer |
| [`BACKUP_RESTORE.md`](BACKUP_RESTORE.md) | backing up or restoring Keycloak data, gateway routes, the route manifest, the tunnel map or the webapp DB |
| [`NO_PANEL.md`](NO_PANEL.md) | running gateway-only, gateway + tunnel or gateway + tunnel + client without the webapp |
| [`UPGRADES.md`](UPGRADES.md) | moving a deployment to a newer source checkout/image |
| [`SECRET_ROTATION.md`](SECRET_ROTATION.md) | rotating the panel database encryption key or recovering from `secret_key_mismatch` |
| [`KEYCLOAK_FEDERATION.md`](KEYCLOAK_FEDERATION.md) | administering the gateway realm from the panel and federating/syncing an external OIDC/SAML/LDAP identity source |
| [`KEYCLOAK_BROKERING_UI.md`](KEYCLOAK_BROKERING_UI.md) | replicating the Other Realm → Vindegis OIDC broker in the Keycloak Admin Console, with screenshots and the PKCE fix |

General rules that apply everywhere:

* Use **one source checkout/release line** for gateway, tunnel and client.
* Keep the gateway, tunnel and admin panel off public interfaces. Only the TLS
  edge is public; see [`../ACCESS_POLICY.md`](../ACCESS_POLICY.md).
* Standalone templates set `GATEWAY_STRICT_STARTUP=true`, so a missing
  `SESSION_SECRET`, `NO_AUTH=true`, a missing `GATEWAY_UPSTREAM_SECRET` for an
  HTTP/WS route, or a missing/distinct `GATEWAY_TUNNEL_SECRET` for a tunnel route
  stops startup with a clear message.
* Back up before any upgrade or route/Keycloak change.
