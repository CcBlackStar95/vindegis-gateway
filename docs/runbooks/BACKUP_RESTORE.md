# Backup and restore

Back up the state that is not in the source checkout. A backup is only useful if
the matching secrets and configuration are recoverable too; store secrets in
your secret manager, not in the backup directory.

## What to back up

| State | Development path | Production source |
|---|---|---|
| Keycloak realm, users, clients, roles | `dev/keycloak/data/` (untracked) | the Keycloak database/volume (`WEBAPP_KEYCLOAK_*` points at the same realm) |
| Gateway routes | `dev/runtime/gateway/routes.json` | `WEBAPP_GATEWAY_ROUTES_PATH` / the file mounted as `GATEWAY_ROUTES` |
| Panel route ownership manifest | `dev/runtime/gateway/routes.json.managed` | the `<routes_path>.managed` sidecar next to the routes file |
| Tunnel service map | `dev/runtime/tunnel/services.json` | `WEBAPP_TUNNEL_MAP_PATH` / the file mounted as `TUNNEL_MAP_FILE` |
| Webapp database | `webapp-data` volume (`/app/data/webapp.db`) | `WEBAPP_DB_URL` (SQLite by default) |
| Service env/secrets | panel environment store (encrypted with `WEBAPP_SECRET_KEY`) | `WEBAPP_SECRET_KEY` and the database |
| Deployment config | `dev/*.yml`, `.env` files | the operator's compose/systemd files and `.env`/secret files |

The routes file and its `.managed` sidecar must be restored **together**: the
sidecar lists only panel-owned route names, and a mismatch can make a later
`apply` treat standalone routes incorrectly. See
[`../ROUTE_OWNERSHIP.md`](../ROUTE_OWNERSHIP.md).

## Consistent backup

### Development stack

```sh
# Stop the writers for a consistent SQLite copy, or use sqlite3 .backup.
docker compose -f dev/docker-compose.yml stop webapp-backend
mkdir -p backup
cp -a dev/keycloak/data backup/keycloak-data
cp -a dev/runtime/gateway/routes.json backup/routes.json
cp -a dev/runtime/gateway/routes.json.managed backup/routes.json.managed 2>/dev/null || true
cp -a dev/runtime/tunnel/services.json backup/tunnel-services.json 2>/dev/null || true
VOLUME="$(docker volume ls -qf name=webapp-data | head -n1)"
docker run --rm -v "$VOLUME":/data -v "$PWD/backup":/backup \
  alpine tar -czf /backup/webapp-data.tar.gz -C /data .
docker compose -f dev/docker-compose.yml start webapp-backend
```

The compose file sets `name: vindegis-dev`, so the volume is
`vindegis-dev_webapp-data`. The `VOLUME=` filter above picks the active
`*webapp-data` volume; if more than one exists, set `VOLUME` explicitly. For a
live SQLite database prefer
`sqlite3 /path/webapp.db ".backup '/backup/webapp.db'"`; do not copy a database
while it is being written.

### Production (no panel)

Gateway-only and gateway + tunnel deployments have no webapp DB. Back up the
routes file, the route manifest if the panel ever owned routes, the tunnel map,
the Keycloak data and the `.env`/secret files. Keep a copy of the exact image
digests/source commit used.

## Restore

1. Stop the gateway, tunnel and webapp backend. Do not leave a half-restored
   gateway serving traffic.
2. Restore Keycloak first (it issues the tokens every other component checks).
3. Restore the routes file **and** `routes.json.managed` from the same backup.
4. Restore the tunnel map (or remove it and let the panel rewrite it).
5. Restore the webapp DB and the same `WEBAPP_SECRET_KEY`; without the key, the
   encrypted environment values cannot be read.
6. Start the tunnel, then the gateway, then the webapp. Check:
   * `GET /healthz` on the gateway and tunnel;
   * the gateway startup log lists the expected routes;
   * a bearer request to each public prefix returns the expected status;
   * `/tunnel/<service>` with a service role still opens, and a role for another
     service is still refused;
   * the panel's Gateway page validates/applies without a conflict.
7. Rotate `SESSION_SECRET` after a restore if the backup may have leaked; this
   logs out every browser session.

## Verify a backup without a full restore

In a throwaway stack, mount the candidate routes file and run the gateway
container with `GATEWAY_STRICT_STARTUP=true` plus the same secrets. A malformed
routes file, a missing signing key or a ws route without roles stops startup. Run
the gateway test suite against the built image for the request path.

## Retention

Keep at least one backup outside the host, encrypt it, and record which source
commit/image digests and Keycloak realm version it belongs to. Test a restore
periodically; a backup that has never been restored is only a hypothesis.
