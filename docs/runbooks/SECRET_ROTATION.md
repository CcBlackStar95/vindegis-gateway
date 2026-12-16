# Panel secret-key rotation

The panel encrypts environment values and panel-managed S3 signing keys with
`WEBAPP_SECRET_KEY`. Rotating that key is a two-step operation because existing
ciphertexts were produced with the old key.

## Before you start

- Take a backup of the panel database and the gateway routes document.
- Keep the old key available until re-encryption has completed.
- Run the panel from the same release line as this runbook.

## Steps

1. Set the new key in the panel environment:

   ```sh
   WEBAPP_SECRET_KEY=<new-key>
   WEBAPP_SECRET_KEY_PREVIOUS=<old-key>
   ```

   `WEBAPP_SECRET_KEY_PREVIOUS` accepts a comma-separated list, which allows
   more than one rotation step without downtime. New writes always use
   `WEBAPP_SECRET_KEY`.

2. Restart the panel and confirm that a service detail page opens and a
   deployment can read its environment.

3. Re-encrypt every stored value with the new key:

   ```sh
   docker compose exec webapp-backend python -m app.reencrypt_secrets
   ```

   The command is idempotent. It refuses to commit if any value cannot be
   decrypted, so a wrong or missing previous key cannot leave a partially
   rotated database.

4. Remove `WEBAPP_SECRET_KEY_PREVIOUS` and restart the panel.

5. Confirm that a service detail page opens and that a deployment reads the
   environment successfully.

## Failure handling

- `secret_key_mismatch` means the panel cannot decrypt a stored value. Restore
  the matching key in `WEBAPP_SECRET_KEY`/`WEBAPP_SECRET_KEY_PREVIOUS`, then
  rerun step 3.
- Do not delete the old key or the backup until step 5 succeeds.
- The gateway routes document contains decrypted S3 signing keys while it is
  in use. Keep it on a private volume and treat it as a secret. The panel writes
  it with `WEBAPP_GATEWAY_ROUTES_MODE` (default `0644` so the unprivileged
  gateway can read it; use `0640` or `0600` only when backend and gateway share
  a UID/GID).

## Hop-secret rotation (`GATEWAY_TUNNEL_SECRET`, `GATEWAY_UPSTREAM_SECRET`)

These are server-side shared assertions, not user credentials. The receiver
accepts the current value plus an optional comma-separated previous list.

### Tunnel

1. Generate the new value with `openssl rand -hex 32`.
2. On the tunnel, set `GATEWAY_TUNNEL_SECRET=<new>` and
   `GATEWAY_TUNNEL_SECRET_PREVIOUS=<old>`; restart. The tunnel accepts both.
3. On the gateway, set `GATEWAY_TUNNEL_SECRET=<new>`; restart. New handshakes
   use the new value.
4. Wait at least `TUNNEL_MAX_AGE` plus the 10% jitter, then remove
   `GATEWAY_TUNNEL_SECRET_PREVIOUS` from the tunnel and restart.

### Application upstreams

The gateway sends only `GATEWAY_UPSTREAM_SECRET`. Each validating upstream should
accept a `GATEWAY_UPSTREAM_SECRET_PREVIOUS` list. Add the new value to every
upstream first, switch the gateway, then remove the old value after propagation.
Because one value is shared by all app upstreams, this is a coordinated
operation; per-upstream secrets or a signed, audience-scoped assertion are the
long-term isolation options.
