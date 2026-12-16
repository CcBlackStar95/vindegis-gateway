# Revocation runbook

Applies to the gateway and the `webapp` backend.

## Scope

Authentication is **stateless** by default. The gateway and backend verify
Keycloak JWTs locally against the realm JWKS, and browser logins use an encrypted
`lua-resty-session` cookie. Neither component keeps shared session state. Access
tokens are kept short; without introspection there is no per-token or per-user
immediate revocation.

## Current windows

| Credential | When access ends | Re-checked against Keycloak? |
|---|---|---|
| Bearer access token | `exp` plus `JWT_LEEWAY` (default `10` s). The dev realm sets `accessTokenLifespan: 300`; verify your own realm. | Only with `TOKEN_INTROSPECTION=true` (cached per TTL) |
| Browser OIDC session cookie | `lua-resty-session` defaults: 15 min idle, 1 h rolling, 1 day absolute. | No |
| Open tunnel / WebSocket | `TUNNEL_MAX_AGE` (default `1800` s, ±10%), then closed by the tunnel. No mid-stream revalidation. | No |

These windows are independent. Expiring a bearer token does not end an open
browser session, and neither ends a live tunnel.

## Optional near-immediate revocation

`TOKEN_INTROSPECTION=true` makes the gateway ask Keycloak about each bearer or
`auth_token` JWT after local verification. The answer is cached for
`TOKEN_INTROSPECTION_TTL` seconds (default 10, max 60), so a disabled user or
revoked token is refused within one TTL. A disabled user's existing token
introspects `active:false` and the gateway returns **401 `token_inactive`**.

| Variable | Purpose |
|---|---|
| `TOKEN_INTROSPECTION` | enable the check (default `false`) |
| `KEYCLOAK_INTROSPECTION_ENDPOINT` | default `<KEYCLOAK_ISSUER>/protocol/openid-connect/token/introspect` |
| `KEYCLOAK_INTROSPECTION_CLIENT_ID` / `_SECRET` | confidential client allowed to introspect the gateway's tokens |
| `TOKEN_INTROSPECTION_TTL` | cache seconds (1–60, default 10) |
| `TOKEN_INTROSPECTION_TIMEOUT_MS` | per-call timeout (50–5000, default 500) |
| `TOKEN_INTROSPECTION_FAIL_CLOSED` | default `false`; `true` returns 503 during an outage |

- Fail open on outages by default, with a 5 s cooldown. A 4xx/TLS/configuration
  error fails closed with 503.
- Covers bearer tokens and the `auth_token` cookie JWT. Browser sessions keep
  their own idle/rolling/absolute windows; disabling the user blocks new logins
  and refreshes, and the session ends at its timeout (or rotate
  `SESSION_SECRET`).
- Requires a confidential client; the public PKCE gateway client cannot
  introspect. Metrics are listed in
  [`CONFIGURATION.md#observability`](CONFIGURATION.md#observability).

## What Keycloak actions do

Disabling a user or logging out at Keycloak does **not** invalidate an
already-issued access token unless gateway introspection is enabled. It revokes
the Keycloak session and refresh token, preventing **new** logins and
**refreshes**, but the JWT remains cryptographically valid until `exp`. A browser
session cookie is likewise not re-checked per request.

## Disable one user

1. In the Keycloak Admin Console, log out the user's sessions, set **Enabled**
   off and remove the user's roles.
2. With `TOKEN_INTROSPECTION=true`, existing bearer tokens are refused within
   `TOKEN_INTROSPECTION_TTL`. Without it, wait at least
   `accessTokenLifespan + JWT_LEEWAY` (310 s for the dev/default `300 + 10`)
   before treating bearer access as gone.
3. Browser sessions are not checked per request. To end them, rotate
   `SESSION_SECRET` and restart the gateway; this logs out **every** user.
   Otherwise wait for the cookie's idle/rolling/absolute expiry.
4. Existing tunnels remain until `TUNNEL_MAX_AGE`. Restarting the gateway or
   tunnel closes them, but a still-valid bearer token can reconnect.

If you must cut one user off immediately without introspection, block their
client at the edge or network layer; there is no per-user switch in the gateway.

## Emergency global revocation

1. Disable the affected Keycloak users and revoke their sessions.
2. Rotate `SESSION_SECRET` and restart **every** gateway replica. This
   invalidates all gateway session cookies.
3. Wait out access-token expiry, enable introspection, or block affected clients
   at the edge. Without one of these, issued JWTs stay valid until `exp`.
4. Restart the tunnel/gateway to close existing streams if needed. A still-valid
   token can reopen a tunnel until it expires.

## Verification

- Read the realm's `accessTokenLifespan` and confirm it matches your incident
  timeline. Keep `JWT_LEEWAY` small.
- Set an explicit, shared `SESSION_SECRET` on every replica so rotation is one
  coordinated action.
- Watch the JSON access log and internal `/metrics` for `auth_failures`,
  `active_streams`, `introspection_denied` and `introspection_errors`.
- The gateway and backend token matrices are described in
  [`../tests/README.md`](../tests/README.md); the backend verifies tokens locally
  and does not introspect.

## Limitations

Without introspection, per-user immediate revocation is **not supported**: the
shortest guaranteed cut-off is the access-token window, while browser sessions
and tunnels keep their own timers. Enable `TOKEN_INTROSPECTION` to cut the bearer
window to the cache TTL. Instant browser-session revocation would need shared
session state or a Redis/epoch check.
