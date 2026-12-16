# Changelog

All notable changes to the `vindegis-client` package are documented here.
The project follows semantic versioning; release tags use `client-v<version>`.

## 0.1.0 - 2026-12-16

First release under the Vindegis name.

* First pip-installable `vindegis-client` package, with the `vindegis-client`
  console script and `python -m vindegis_client`.
* Application API: `start_tunnel()` / `TunnelServer` async context manager.
* Keycloak password grant with refresh-token support and one 401/403 retry. The
  password grant is opt-in via `ALLOW_PASSWORD_GRANT=1` because it bypasses MFA.
* OAuth 2.0 authorization-code login with S256 PKCE and a loopback callback for
  interactive desktop MFA (`USE_LOOPBACK_PKCE=1`, `OAUTH_REDIRECT_URI`). The
  system browser opens the Keycloak password/MFA flow and returns to the client.
* OAuth 2.0 device-authorization login for headless/container MFA deployments
  (`USE_DEVICE_CODE=1`, `KEYCLOAK_DEVICE_URL`), with S256 PKCE
  (`code_challenge`/`code_verifier`) and refresh-token persistence.
* `USER_AGENT` overrides the User-Agent sent to the Keycloak device/token
  endpoint when an edge/WAF rejects the default; a 401/403 with an HTML body now
  says so instead of only reporting the status.
* The WebSocket close code and reason are logged for each tunnel stream.
* Refresh-token rotation is enabled on new bootstrap realms; the client warns
  when a rotated token is returned but `REFRESH_TOKEN_FILE` is unset.
* Non-loopback `LOCAL_BIND` values now require `ALLOW_NON_LOOPBACK_BIND=1`;
  container templates set it explicitly. The loopback callback server has a
  socket timeout.
