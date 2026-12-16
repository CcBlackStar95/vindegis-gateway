#!/usr/bin/env python3
"""Bootstrap a Vindegis Keycloak realm without the admin panel.

Creates (idempotently) a realm, the ``db-tunnel`` / ``app-user`` realm roles, a
public gateway OIDC client, a public CLI client (password grant, device-code and
loopback-PKCE browser login) and a user with those roles.  The master-realm admin
password and the bootstrap user's password
are read from environment variables; neither has a default.

Only the Python standard library is used.  No secret or token is ever printed.

Example (development stack):

    KEYCLOAK_ADMIN_PASSWORD=admin \\
    KEYCLOAK_BOOTSTRAP_PASSWORD='change-me' \\
    python deploy/standalone/keycloak/bootstrap.py \\
        --server http://127.0.0.1:8081 --realm vindegis --user dev
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from urllib import error, parse, request

DEFAULT_SERVER = "http://127.0.0.1:8081"
DEFAULT_REALM = "vindegis"
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASSWORD_ENV = "KEYCLOAK_ADMIN_PASSWORD"
DEFAULT_USER = "dev"
DEFAULT_USER_PASSWORD_ENV = "KEYCLOAK_BOOTSTRAP_PASSWORD"
DEFAULT_ROLES = ("db-tunnel", "app-user")
DEFAULT_GATEWAY_CLIENT_ID = "vindegis-gateway"
DEFAULT_CLI_CLIENT_ID = "vindegis-cli"
DEFAULT_REDIRECT_URIS = ("http://127.0.0.1:8080/*",)
DEFAULT_CLI_REDIRECT_URIS = ("http://127.0.0.1:8765/callback",)
REQUEST_TIMEOUT = 30

ROLE_DESCRIPTIONS = {
    "db-tunnel": "Open the WebSocket tunnel to raw TCP services",
    "app-user": "Use application routes that require an ordinary user",
}


class BootstrapError(Exception):
    """A safe, user-facing bootstrap failure (no secrets)."""


class ApiError(BootstrapError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__("HTTP %d: %s" % (status, message))


def _safe_message(raw: bytes) -> str:
    """Return Keycloak's error text only, never the request or secrets."""
    if not raw:
        return "no error message"
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        text = raw.decode("utf-8", "replace").strip()
        return text[:300] or "no error message"
    if isinstance(payload, dict):
        for key in ("errorMessage", "error_description", "error", "message"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:300]
    return "no error message"


def _quote(value: str) -> str:
    return parse.quote(value, safe="")


class Bootstrapper:
    def __init__(self, args: argparse.Namespace, admin_password: str,
                 user_password: str | None, user_password_env_set: bool) -> None:
        self.args = args
        self.admin_password = admin_password
        self.user_password = user_password
        self.user_password_env_set = user_password_env_set
        self.base = args.server.rstrip("/")
        self.realm_path = "/admin/realms/%s" % _quote(args.realm)
        self.token: str | None = None
        self.timeout = REQUEST_TIMEOUT
        self.dry_run = args.dry_run
        self.actions: dict[str, str] = {}

    # -- HTTP ---------------------------------------------------------

    def _api(self, method: str, path: str, *, body=None, form=None,
             allow_404: bool = False, ok=(200, 201, 204)):
        url = self.base + path
        headers = {"Accept": "application/json"}
        data = None
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if form is not None:
            data = parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(url, data=data, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                status = response.status
                raw = response.read()
        except error.HTTPError as exc:
            raw = exc.read()
            if allow_404 and exc.code == 404:
                return 404, None
            raise ApiError(exc.code, _safe_message(raw)) from None
        except error.URLError as exc:
            raise BootstrapError(
                "cannot reach %s: %s" % (url, exc.reason)
            ) from None
        if status not in ok:
            raise ApiError(status, _safe_message(raw))
        if not raw:
            return status, None
        try:
            return status, json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return status, None

    def _say(self, message: str) -> None:
        if self.dry_run:
            message = "[dry-run] " + message
        print(message)

    # -- steps --------------------------------------------------------

    def _admin_token(self) -> str:
        self._say("Obtaining a master-realm admin token (admin-cli password grant)...")
        _, payload = self._api(
            "POST",
            "/realms/master/protocol/openid-connect/token",
            form={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self.args.admin_user,
                "password": self.admin_password,
            },
            ok=(200,),
        )
        if not isinstance(payload, dict) or not payload.get("access_token"):
            raise BootstrapError("token endpoint returned no access_token")
        return str(payload["access_token"])

    def _realm_exists(self) -> bool:
        status, _ = self._api("GET", self.realm_path, allow_404=True)
        return status != 404

    def _create_realm(self) -> None:
        body = {
            "realm": self.args.realm,
            "enabled": True,
            "accessTokenLifespan": 300,
            "ssoSessionIdleTimeout": 900,
            "ssoSessionMaxLifespan": 3600,
            "revokeRefreshToken": True,
            "refreshTokenMaxReuse": 0,
        }
        self._api("POST", "/admin/realms", body=body)

    def _enable_refresh_rotation(self) -> None:
        _, realm = self._api("GET", self.realm_path)
        if not isinstance(realm, dict):
            raise BootstrapError("realm representation is not an object")
        if (realm.get("revokeRefreshToken") is True
                and realm.get("refreshTokenMaxReuse") == 0):
            self.actions["realm-refresh-rotation"] = "already enabled"
            return
        if self.dry_run:
            self.actions["realm-refresh-rotation"] = "would enable"
            return
        realm["revokeRefreshToken"] = True
        realm["refreshTokenMaxReuse"] = 0
        self._api("PUT", self.realm_path, body=realm)
        self.actions["realm-refresh-rotation"] = "enabled"

    def _enforce_realm_pkce(self) -> None:
        # Keycloak 26.4 has no realm-level PKCE switch; enforce it on every
        # standard-flow client instead.
        _, clients = self._api("GET", self.realm_path + "/clients")
        if not isinstance(clients, list):
            raise BootstrapError("client list is not an array")
        changed = 0
        for client in clients:
            if not client.get("standardFlowEnabled") or client.get("bearerOnly"):
                continue
            attributes = dict(client.get("attributes") or {})
            if attributes.get("pkce.code.challenge.method") == "S256":
                continue
            changed += 1
            if self.dry_run:
                continue
            attributes["pkce.code.challenge.method"] = "S256"
            client["attributes"] = attributes
            self._api(
                "PUT",
                self.realm_path + "/clients/" + _quote(client["id"]),
                body=client,
            )
        self.actions["realm-pkce"] = (
            "would set S256 on %d client(s)" % changed
            if self.dry_run
            else "set S256 on %d client(s)" % changed
        )

    def _ensure_role(self, name: str):
        path = self.realm_path + "/roles/" + _quote(name)
        status, role = self._api("GET", path, allow_404=True)
        if status != 404:
            self.actions["role:" + name] = "exists"
            return role
        if self.dry_run:
            self.actions["role:" + name] = "would create"
            return {"name": name}
        body = {"name": name}
        description = ROLE_DESCRIPTIONS.get(name)
        if description:
            body["description"] = description
        self._api("POST", self.realm_path + "/roles", body=body)
        _, role = self._api("GET", path)
        self.actions["role:" + name] = "created"
        return role

    def _ensure_client(self, client_id: str, *, standard_flow: bool,
                       direct_grants: bool, redirect_uris,
                       device_grants: bool = False, pkce: bool = False) -> None:
        key = "client:" + client_id
        query = parse.urlencode({"clientId": client_id})
        _, clients = self._api(
            "GET", self.realm_path + "/clients?" + query
        )
        if not clients:
            if self.dry_run:
                self.actions[key] = "would create"
                return
            attributes = {}
            if device_grants:
                attributes["oauth2.device.authorization.grant.enabled"] = "true"
            if pkce:
                attributes["pkce.code.challenge.method"] = "S256"
            body = {
                "clientId": client_id,
                "name": (
                    "Vindegis CLI"
                    if client_id == self.args.cli_client_id
                    else "Vindegis Gateway"
                ),
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": True,
                "bearerOnly": False,
                "standardFlowEnabled": standard_flow,
                "directAccessGrantsEnabled": direct_grants,
                "implicitFlowEnabled": False,
                "serviceAccountsEnabled": False,
                "redirectUris": list(redirect_uris),
                "webOrigins": [],
                "attributes": attributes,
            }
            self._api("POST", self.realm_path + "/clients", body=body)
            self.actions[key] = "created"
            return

        existing = dict(clients[0])
        desired = {
            "clientId": client_id,
            "enabled": True,
            "protocol": "openid-connect",
            "publicClient": True,
            "bearerOnly": False,
            "standardFlowEnabled": standard_flow,
            "directAccessGrantsEnabled": direct_grants,
            "implicitFlowEnabled": False,
            "serviceAccountsEnabled": False,
        }
        if device_grants or pkce:
            attributes = dict(existing.get("attributes") or {})
            if device_grants:
                attributes["oauth2.device.authorization.grant.enabled"] = "true"
            if pkce:
                attributes["pkce.code.challenge.method"] = "S256"
            desired["attributes"] = attributes
        if redirect_uris:
            merged = sorted(set(existing.get("redirectUris") or [])
                            | set(redirect_uris))
            desired["redirectUris"] = merged

        changed = False
        for key_name, value in desired.items():
            current = existing.get(key_name)
            if key_name == "redirectUris":
                if sorted(current or []) != sorted(value or []):
                    changed = True
                    break
            elif current != value:
                changed = True
                break
        if not changed:
            self.actions[key] = "unchanged"
            return
        if self.dry_run:
            self.actions[key] = "would update"
            return
        updated = existing
        updated.update(desired)
        updated.pop("secret", None)
        self._api(
            "PUT",
            self.realm_path + "/clients/" + _quote(str(existing["id"])),
            body=updated,
        )
        self.actions[key] = "updated"

    def _find_user(self):
        query = parse.urlencode({"username": self.args.user, "exact": "true"})
        _, users = self._api(
            "GET", self.realm_path + "/users?" + query
        )
        if users:
            return users[0]
        return None

    def _user_profile(self):
        """Return the profile values Keycloak's default user profile requires.

        Keycloak 26 rejects password-grant tokens with "Account is not fully set
        up" when first/last name or email are missing.  Only missing values are
        filled for an existing user; real values are never overwritten.  When
        --email is omitted, use a reserved-TLD placeholder that cannot receive
        mail, and document that production should pass a real address.
        """
        first_name = self.args.user
        last_name = "User"
        email = self.args.email or (self.args.user + "@vindegis.invalid")
        return first_name, last_name, email

    def _placeholder_note(self, email: str) -> None:
        if not self.args.email:
            self._say(
                "note: --email not set; using placeholder %s "
                "(Keycloak requires an email address)" % email
            )

    def _ensure_user(self):
        first_name, last_name, email = self._user_profile()

        existing = self._find_user()
        if existing is None:
            if self.dry_run:
                self._placeholder_note(email)
                self.actions["user"] = "would create"
                return None
            self._placeholder_note(email)
            body = {
                "username": self.args.user,
                "enabled": True,
                "firstName": first_name,
                "lastName": last_name,
                "email": email,
                "emailVerified": True,
            }
            self._api("POST", self.realm_path + "/users", body=body)
            existing = self._find_user()
            if existing is None:
                raise BootstrapError("user %r was not created" % self.args.user)
            self.actions["user"] = "created"
            return existing

        self.actions["user"] = "exists"
        updates = {}
        if not existing.get("firstName"):
            updates["firstName"] = first_name
        if not existing.get("lastName"):
            updates["lastName"] = last_name
        if self.args.email:
            if (existing.get("email") != self.args.email
                    or not existing.get("emailVerified")):
                updates["email"] = self.args.email
                updates["emailVerified"] = True
        elif not existing.get("email"):
            self._placeholder_note(email)
            updates["email"] = email
            updates["emailVerified"] = True

        if not updates:
            return existing
        if self.dry_run:
            self.actions["user"] = "exists (would fill missing profile fields)"
            return existing
        updated = dict(existing)
        updated.update(updates)
        self._api(
            "PUT",
            self.realm_path + "/users/" + _quote(str(existing["id"])),
            body=updated,
        )
        self.actions["user"] = "exists (profile fields filled)"
        return updated

    def _reset_password(self, user) -> None:
        if not self.user_password_env_set:
            self.actions["password"] = (
                "skipped (%s is not set)" % self.args.user_password_env
            )
            return
        if user is None:
            self.actions["password"] = "would set"
            return
        if self.dry_run:
            self.actions["password"] = "would set"
            return
        self._api(
            "PUT",
            self.realm_path + "/users/" + _quote(str(user["id"]))
            + "/reset-password",
            body={
                "type": "password",
                "value": self.user_password,
                "temporary": False,
            },
        )
        self.actions["password"] = "reset"

    def _ensure_user_roles(self, user, roles) -> None:
        if user is None:
            added = ", ".join(role["name"] for role in roles)
            self.actions["roles-added"] = (
                "would add " + added if self.dry_run
                else "none (user not created)"
            )
            return
        user_path = (self.realm_path + "/users/"
                     + _quote(str(user["id"])) + "/role-mappings/realm")
        _, current = self._api("GET", user_path)
        current_names = {role.get("name") for role in (current or [])}
        missing = [role for role in roles if role["name"] not in current_names]
        if not missing:
            self.actions["roles-added"] = "none (already assigned)"
            return
        if self.dry_run:
            self.actions["roles-added"] = (
                "would add " + ", ".join(role["name"] for role in missing)
            )
            return
        self._api("POST", user_path, body=missing)
        self.actions["roles-added"] = (
            "added " + ", ".join(role["name"] for role in missing)
        )

    # -- reporting ----------------------------------------------------

    def _plan_missing_realm(self) -> None:
        self.actions["realm"] = "would create"
        self.actions["realm-pkce"] = "would set S256 on managed clients"
        self.actions["realm-refresh-rotation"] = "would enable"
        for role in self.args.roles:
            self.actions["role:" + role] = "would create"
        self.actions["client:" + self.args.gateway_client_id] = "would create"
        self.actions["client:" + self.args.cli_client_id] = "would create"
        self.actions["user"] = "would create"
        self.actions["password"] = (
            "would set" if self.user_password_env_set
            else "skipped (%s is not set)" % self.args.user_password_env
        )
        self.actions["roles-added"] = (
            "would add " + ", ".join(self.args.roles)
        )

    def _print_summary(self, realm_action: str) -> None:
        print("")
        print("Keycloak bootstrap summary (no secrets):")
        print("  server:          %s" % self.base)
        print("  realm:           %s (%s)" % (self.args.realm, realm_action))
        print("  realm PKCE:      %s" % self.actions.get("realm-pkce", "unknown"))
        print("  refresh rotation:%s" % (" " + self.actions.get("realm-refresh-rotation", "unknown")))
        print("  roles:")
        for role in self.args.roles:
            print("    - %-24s %s" % (
                role, self.actions.get("role:" + role, "unknown")))
        print("  gateway client:  %s (%s)" % (
            self.args.gateway_client_id,
            self.actions.get("client:" + self.args.gateway_client_id, "unknown")))
        print("  CLI client:      %s (%s)" % (
            self.args.cli_client_id,
            self.actions.get("client:" + self.args.cli_client_id, "unknown")))
        print("  user:            %s (%s)" % (
            self.args.user, self.actions.get("user", "unknown")))
        print("  password:        %s" % self.actions.get("password", "unknown"))
        print("  role grants:     %s" % self.actions.get("roles-added", "unknown"))

        audience = ",".join(dict.fromkeys([
            self.args.gateway_client_id, self.args.cli_client_id,
        ]))
        token_url = (self.base + "/realms/" + _quote(self.args.realm)
                     + "/protocol/openid-connect/token")
        issuer = self.base + "/realms/" + _quote(self.args.realm)
        print("")
        print("Gateway environment:")
        print("  KEYCLOAK_ISSUER=%s" % issuer)
        print("  KEYCLOAK_CLIENT_ID=%s" % self.args.gateway_client_id)
        print("  JWT_AUDIENCE=%s" % audience)
        print("")
        print("Client environment:")
        print("  KEYCLOAK_ISSUER=%s" % issuer)
        print("  KEYCLOAK_TOKEN_URL=%s" % token_url)
        print("  KEYCLOAK_CLIENT_ID=%s" % self.args.cli_client_id)

    def run(self) -> int:
        self.token = self._admin_token()

        if self._realm_exists():
            realm_action = "exists (settings left unchanged)"
        else:
            if self.dry_run:
                self._plan_missing_realm()
                self._print_summary("would create")
                return 0
            self._create_realm()
            realm_action = "created"

        if realm_action == "created":
            self.actions["realm-pkce"] = "set S256 on managed clients"
            self.actions["realm-refresh-rotation"] = "enabled (new realm)"
        else:
            if self.args.enforce_realm_pkce:
                self._enforce_realm_pkce()
            else:
                self.actions["realm-pkce"] = (
                    "not changed (use --enforce-realm-pkce)"
                )
            if self.args.enable_refresh_rotation:
                self._enable_refresh_rotation()
            else:
                self.actions["realm-refresh-rotation"] = (
                    "not changed (use --enable-refresh-rotation)"
                )

        role_reps = []
        for role in self.args.roles:
            rep = self._ensure_role(role)
            if rep is not None:
                role_reps.append(rep)

        self._ensure_client(
            self.args.gateway_client_id,
            standard_flow=True,
            direct_grants=False,
            redirect_uris=self.args.redirect_uris,
            pkce=True,
        )
        self._ensure_client(
            self.args.cli_client_id,
            standard_flow=True,
            direct_grants=False,
            redirect_uris=self.args.cli_redirect_uris,
            device_grants=True,
            pkce=True,
        )

        user = self._ensure_user()
        self._reset_password(user)
        self._ensure_user_roles(user, role_reps)

        self._print_summary(realm_action)
        return 0


def _parse_args(argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create/update a Vindegis Keycloak realm without the "
                    "admin panel. Secrets are read from environment variables.",
    )
    parser.add_argument("--server", default=DEFAULT_SERVER,
                        help="Keycloak base URL (default: %(default)s)")
    parser.add_argument("--realm", default=DEFAULT_REALM,
                        help="realm name (default: %(default)s)")
    parser.add_argument("--admin-user", default=DEFAULT_ADMIN_USER,
                        help="master-realm admin username (default: %(default)s)")
    parser.add_argument("--admin-password-env",
                        default=DEFAULT_ADMIN_PASSWORD_ENV,
                        help="env var holding the admin password "
                             "(default: %(default)s)")
    parser.add_argument("--user", default=DEFAULT_USER,
                        help="bootstrap username (default: %(default)s)")
    parser.add_argument("--user-password-env",
                        default=DEFAULT_USER_PASSWORD_ENV,
                        help="env var holding the user password; when unset the "
                             "password is not changed (default: %(default)s)")
    parser.add_argument("--email", default=None,
                        help="email for the bootstrap user "
                             "(default: <user>@vindegis.invalid)")
    parser.add_argument("--role", action="append", dest="roles",
                        metavar="ROLE",
                        help="realm role to create/assign; repeatable "
                             "(default: db-tunnel, app-user)")
    parser.add_argument("--gateway-client-id", default=DEFAULT_GATEWAY_CLIENT_ID,
                        help="public standard-flow gateway client id "
                             "(default: %(default)s)")
    parser.add_argument("--cli-client-id", default=DEFAULT_CLI_CLIENT_ID,
                        help="public CLI client id with device-code and "
                             "loopback-PKCE flows (default: %(default)s)")
    parser.add_argument("--redirect-uri", action="append", dest="redirect_uris",
                        metavar="URI",
                        help="gateway redirect URI; repeatable "
                             "(default: %s)" % DEFAULT_REDIRECT_URIS[0])
    parser.add_argument("--cli-redirect-uri", action="append",
                        dest="cli_redirect_uris", metavar="URI",
                        help="CLI loopback PKCE redirect URI; repeatable "
                             "(default: %s)" % DEFAULT_CLI_REDIRECT_URIS[0])
    parser.add_argument("--enforce-realm-pkce", action="store_true",
                        help="set S256 on every standard-flow client in an "
                             "existing realm (Keycloak 26.4 has no realm-level "
                             "switch; verify panel/admin clients support PKCE)")
    parser.add_argument("--enable-refresh-rotation", action="store_true",
                        help="enable refresh-token rotation on an existing realm "
                             "(clients must persist rotated refresh tokens)")
    parser.add_argument("--dry-run", action="store_true",
                        help="read and report planned changes without writing")
    args = parser.parse_args(argv)
    if not args.roles:
        args.roles = list(DEFAULT_ROLES)
    if not args.redirect_uris:
        args.redirect_uris = list(DEFAULT_REDIRECT_URIS)
    if not args.cli_redirect_uris:
        args.cli_redirect_uris = list(DEFAULT_CLI_REDIRECT_URIS)
    args.roles = list(dict.fromkeys(args.roles))
    args.redirect_uris = list(dict.fromkeys(args.redirect_uris))
    args.cli_redirect_uris = list(dict.fromkeys(args.cli_redirect_uris))
    return args


def main(argv=None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    admin_password = os.environ.get(args.admin_password_env)
    if admin_password is None:
        print("error: environment variable %s is not set"
              % args.admin_password_env, file=sys.stderr)
        return 2
    if not admin_password:
        print("error: environment variable %s is empty"
              % args.admin_password_env, file=sys.stderr)
        return 2

    user_password_env_set = args.user_password_env in os.environ
    user_password = os.environ.get(args.user_password_env)
    if user_password_env_set and not user_password:
        print("error: environment variable %s is empty"
              % args.user_password_env, file=sys.stderr)
        return 2

    bootstrapper = Bootstrapper(
        args,
        admin_password=admin_password,
        user_password=user_password,
        user_password_env_set=user_password_env_set,
    )
    try:
        return bootstrapper.run()
    except ApiError as exc:
        print("error: Keycloak API rejected the request: %s" % exc,
              file=sys.stderr)
        return 1
    except BootstrapError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
