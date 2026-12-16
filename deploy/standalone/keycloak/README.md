# Keycloak bootstrap without the admin panel

`bootstrap.py` creates the realm objects a standalone Vindegis deployment needs,
using the Keycloak Admin API and the master-realm `admin-cli` password grant. It
needs no browser, admin console or `webapp/` container. It is a one-file Python
script (standard library only; Python 3.10+).

`federate_realm.py` is the companion for realm-to-realm OIDC brokering. It creates
a confidential broker client in the source realm and an OIDC Identity Provider in
the Vindegis realm with `syncMode=IMPORT`. Passwords are not copied: the source
realm authenticates the user, and password/MFA changes there apply on the next
login. See
[`docs/runbooks/KEYCLOAK_FEDERATION.md`](../../../docs/runbooks/KEYCLOAK_FEDERATION.md)
and `python deploy/standalone/keycloak/federate_realm.py --help`.

Both scripts never print passwords or tokens. Secrets are read from environment
variables so they do not appear in process arguments:

| Environment variable | Override flag | Used for |
|---|---|---|
| `KEYCLOAK_ADMIN_PASSWORD` | `--admin-password-env` | master-realm admin password |
| `KEYCLOAK_BOOTSTRAP_PASSWORD` | `--user-password-env` | bootstrap user's password |

Neither has a default secret. If the user-password variable is unset, the script
does not create or reset a password.

## What it creates

Idempotent, in order:

1. A **realm** if absent, enabled, with `accessTokenLifespan=300`,
   `ssoSessionIdleTimeout=900`, `ssoSessionMaxLifespan=3600`,
   `revokeRefreshToken=true` and `refreshTokenMaxReuse=0`. Existing settings are
   left untouched unless `--enforce-realm-pkce` / `--enable-refresh-rotation` are
   passed.
2. Realm roles if absent: `db-tunnel` and `app-user`, or every repeated
   `--role`.
3. A public gateway OIDC client (`standardFlowEnabled=true` with S256 PKCE,
   `directAccessGrantsEnabled=false`) with the configured redirect URIs. Existing
   redirect URIs are kept and the requested ones are merged in.
4. A public CLI client for loopback PKCE and device code (Standard Flow + S256
   PKCE, Device Authorization Grant, Direct Access Grants disabled).
5. The user if absent, with a password only when configured. Requested roles are
   added; existing roles are never removed.

Keycloak 26.4 has no realm-level PKCE switch, so PKCE is set per client. New
gateway and CLI clients get `pkce.code.challenge.method=S256`;
`--enforce-realm-pkce` sets it on every standard-flow client in an existing realm.
Verify panel/admin clients support PKCE first.

Keycloak 26's default user profile requires first name, last name and email before
the password grant works. The script sets `firstName` to the username,
`lastName` to `User`, and uses `--email` when given (otherwise
`<user>@vindegis.invalid`). Existing users get only missing fields filled; pass
`--email` to re-set and verify an unverified address. Existing required actions
are left alone.

`--dry-run` obtains a token, reads the current state and prints the plan without
writing. If the realm does not exist, it stops after printing the planned object
set.

Run `python deploy/standalone/keycloak/bootstrap.py --help` for every option.
Defaults target the development stack:

| Option | Default |
|---|---|
| `--server` | `http://127.0.0.1:8081` |
| `--realm` | `vindegis` |
| `--admin-user` | `admin` |
| `--user` | `dev` |
| `--email` | `<user>@vindegis.invalid` placeholder |
| `--role` (repeatable) | `db-tunnel`, `app-user` |
| `--gateway-client-id` | `vindegis-gateway` |
| `--cli-client-id` | `vindegis-cli` |
| `--redirect-uri` (repeatable) | `http://127.0.0.1:8080/*` |
| `--cli-redirect-uri` (repeatable) | `http://127.0.0.1:8765/callback` |

## Development usage

The dev stack exposes Keycloak on `http://127.0.0.1:8081` with `admin` / `admin`.
Keep the passwords in the environment for the single command.

Bash:

```bash
KEYCLOAK_ADMIN_PASSWORD=admin \
KEYCLOAK_BOOTSTRAP_PASSWORD='choose-a-test-password' \
python deploy/standalone/keycloak/bootstrap.py \
  --server http://127.0.0.1:8081 \
  --realm vindegis \
  --user dev
```

PowerShell:

```powershell
$env:KEYCLOAK_ADMIN_PASSWORD = "admin"
$env:KEYCLOAK_BOOTSTRAP_PASSWORD = "choose-a-test-password"
python deploy/standalone/keycloak/bootstrap.py --server http://127.0.0.1:8081 --realm vindegis --user dev
Remove-Item Env:KEYCLOAK_ADMIN_PASSWORD, Env:KEYCLOAK_BOOTSTRAP_PASSWORD
```

To test without touching an existing realm, use a throwaway realm name and delete
it with the Admin API. Never use the real `vindegis` realm as a test target.

## Production usage

* Use the external HTTPS base URL that clients and the gateway see
  (`--server https://sso.example.com`), not an internal container name; the
  printed issuer/token URL and the realm's `iss` must match.
* Supply both passwords from a secret manager or protected environment, not the
  command line or a committed file. Prefer a dedicated master-realm admin
  account.
* The master realm must allow the `admin-cli` password grant for that account.
  Restrict who can obtain it.
* Run once per environment, then again after changing roles, clients or redirect
  URIs. Existing users' other roles and realm settings are preserved.

## Values for the standalone templates

After a run with the defaults:

| Component | Variable | Value |
|---|---|---|
| Gateway | `KEYCLOAK_ISSUER` | `<server>/realms/<realm>` |
| Gateway | `KEYCLOAK_CLIENT_ID` | `vindegis-gateway` (or `--gateway-client-id`) |
| Gateway | `JWT_AUDIENCE` | `vindegis-gateway,vindegis-cli` unless overridden |
| Client | `KEYCLOAK_TOKEN_URL` | `<server>/realms/<realm>/protocol/openid-connect/token` |
| Client | `KEYCLOAK_CLIENT_ID` | `vindegis-cli` (or `--cli-client-id`) |
| Client | `USE_LOOPBACK_PKCE` | `1` for desktop browser login |
| Client | `OAUTH_REDIRECT_URI` | `http://127.0.0.1:8765/callback` by default |
| Client | `USE_DEVICE_CODE` | `1` for headless/container MFA login |

The gateway's `JWT_AUDIENCE` must accept the `azp`/`aud` of both the gateway and
CLI clients. `db-tunnel` is required by the tunnel route and every client-bridge
user; `app-user` is used by the shipped HTTP example route. Add more roles with
repeated `--role` and map them in your route file.

The CLI client enables Standard Flow with S256 PKCE and Device Authorization
Grant; Direct Access Grants are disabled. Loopback PKCE and device code both send
S256 PKCE. For a non-MFA legacy realm, re-enable Direct Access Grants and set
`ALLOW_PASSWORD_GRANT=1` in the client. The script does not configure MFA
policies; configure OTP/WebAuthn in the realm. No confidential service-account
client is created; add one later for unattended use.

## Revocation and governance

Disabling or logging out a user does not revoke already-issued JWTs: the gateway
verifies them locally until `exp` plus `JWT_LEEWAY`, and a tunnel lasts until
`TUNNEL_MAX_AGE`. See [`docs/REVOCATION.md`](../../../docs/REVOCATION.md).

This script is a convenience for a standalone deployment, not a replacement for
production identity governance. Password policy, MFA, group mapping, federation,
audit retention and admin-account separation remain the operator's IdP
responsibility.

## Errors and safety

On an API error the script prints the HTTP status and Keycloak's safe error text
(for example `HTTP 401: Invalid user credentials`) and exits non-zero. It never
prints the admin password, user password, bearer token or request body.

See [`../README.md`](../README.md) for the templates and
[`docs/COMPATIBILITY.md`](../../../docs/COMPATIBILITY.md) for the component
contract.
