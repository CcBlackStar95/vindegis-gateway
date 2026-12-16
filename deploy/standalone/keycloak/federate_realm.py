#!/usr/bin/env python3
"""Federate another Keycloak realm into the Vindegis realm with OIDC brokering.

This creates/updates:

* a confidential OIDC client in the source realm for the broker redirect;
* an OIDC Identity Provider in the Vindegis realm pointing at that client.

The Vindegis realm imports the user profile on first login
(``syncMode=IMPORT``). Passwords are **not copied**: the source realm always
authenticates the user, so password changes, MFA and account disablement there
apply on the next login. Keycloak does not export password hashes between realms.

Only the Python standard library is used. Secrets are never printed.

Same Keycloak instance (development example):

    KEYCLOAK_ADMIN_PASSWORD=admin \\
    python deploy/standalone/keycloak/federate_realm.py \\
        --source-realm employees --realm vindegis \\
        --server http://127.0.0.1:8081

External Keycloak (the source client must already exist):

    KEYCLOAK_ADMIN_PASSWORD=... KEYCLOAK_SOURCE_CLIENT_SECRET=... \\
    python deploy/standalone/keycloak/federate_realm.py \\
        --source-realm employees --realm vindegis \\
        --server https://sso.example.com/auth \\
        --public-server https://sso.example.com/auth \\
        --source-server https://other-sso.example.com \\
        --source-public-server https://other-sso.example.com \\
        --skip-source-client
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from urllib import error, parse, request

DEFAULT_SERVER = "http://127.0.0.1:8081"
DEFAULT_REALM = "vindegis"
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASSWORD_ENV = "KEYCLOAK_ADMIN_PASSWORD"
DEFAULT_SOURCE_SECRET_ENV = "KEYCLOAK_SOURCE_CLIENT_SECRET"
DEFAULT_ALIAS = "source-realm"
DEFAULT_CLIENT_ID = "vindegis-broker"
DEFAULT_SYNC_MODE = "IMPORT"
REQUEST_TIMEOUT = 30


class FederationError(Exception):
    """A safe, user-facing failure (no secrets)."""


class ApiError(FederationError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__("HTTP %d: %s" % (status, message))


def _safe_message(raw: bytes) -> str:
    if not raw:
        return "no error message"
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return raw.decode("utf-8", "replace").strip()[:300] or "no error message"
    if isinstance(payload, dict):
        for key in ("errorMessage", "error_description", "error", "message"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:300]
    return "no error message"


def _quote(value: str) -> str:
    return parse.quote(value, safe="")


def _fetch_json(url: str) -> dict:
    try:
        with request.urlopen(url, timeout=REQUEST_TIMEOUT) as response:
            raw = response.read()
    except error.HTTPError as exc:
        raise ApiError(exc.code, _safe_message(exc.read())) from None
    except error.URLError as exc:
        raise FederationError("cannot reach %s: %s" % (url, exc.reason)) from None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise FederationError("discovery endpoint did not return JSON") from None
    if not isinstance(payload, dict):
        raise FederationError("discovery endpoint did not return an object")
    return payload


class Federator:
    def __init__(self, args: argparse.Namespace, admin_password: str) -> None:
        self.args = args
        self.admin_password = admin_password
        self.server = args.server.rstrip("/")
        self.public_server = args.public_server.rstrip("/")
        self.source_server = args.source_server.rstrip("/")
        self.source_public_server = args.source_public_server.rstrip("/")
        self.target_path = "/admin/realms/%s" % _quote(args.realm)
        self.source_path = "/admin/realms/%s" % _quote(args.source_realm)
        self.token: str | None = None
        self.dry_run = args.dry_run
        self.source_client_secret = ""

    def _say(self, message: str) -> None:
        if self.dry_run:
            message = "[dry-run] " + message
        print(message)

    def _api(
        self,
        method: str,
        path: str,
        *,
        body=None,
        form=None,
        allow_404: bool = False,
        ok=(200, 201, 204),
    ):
        url = self.server + path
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
            with request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
                status = response.status
                raw = response.read()
                location = response.headers.get("Location")
        except error.HTTPError as exc:
            raw = exc.read()
            if allow_404 and exc.code == 404:
                return 404, None, None
            raise ApiError(exc.code, _safe_message(raw)) from None
        except error.URLError as exc:
            raise FederationError(
                "cannot reach %s: %s" % (url, exc.reason)
            ) from None
        if status not in ok:
            raise ApiError(status, _safe_message(raw))
        if not raw:
            return status, None, location
        try:
            return status, json.loads(raw.decode("utf-8")), location
        except (ValueError, UnicodeDecodeError):
            return status, None, location

    def _admin_token(self) -> str:
        self._say("Obtaining a target-realm admin token (admin-cli password grant)...")
        _, payload, _ = self._api(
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
            raise FederationError("token endpoint returned no access_token")
        return str(payload["access_token"])

    def _realm_exists(self, path: str) -> bool:
        status, _, _ = self._api("GET", path, allow_404=True)
        return status != 404

    def _discovery(self) -> dict:
        if self.args.source_discovery:
            url = self.args.source_discovery
        else:
            url = (
                self.source_public_server
                + "/realms/"
                + _quote(self.args.source_realm)
                + "/.well-known/openid-configuration"
            )
        self._say("Reading source discovery from %s" % url)
        discovery = _fetch_json(url)
        required = (
            "issuer",
            "authorization_endpoint",
            "token_endpoint",
            "jwks_uri",
        )
        missing = [key for key in required if not discovery.get(key)]
        if missing:
            raise FederationError(
                "source discovery is missing: " + ", ".join(missing)
            )
        return discovery

    def _broker_redirect_uri(self) -> str:
        return (
            self.public_server
            + "/realms/"
            + _quote(self.args.realm)
            + "/broker/"
            + _quote(self.args.alias)
            + "/endpoint"
        )

    def _find_source_client(self) -> dict | None:
        _, clients, _ = self._api(
            "GET",
            self.source_path
            + "/clients?clientId="
            + _quote(self.args.source_client_id),
        )
        if not isinstance(clients, list) or not clients:
            return None
        return clients[0]

    def _source_client_secret_value(self, client_uuid: str) -> str:
        _, payload, _ = self._api(
            "GET",
            self.source_path + "/clients/" + _quote(client_uuid) + "/client-secret",
        )
        if not isinstance(payload, dict) or not payload.get("value"):
            raise FederationError("source client secret was not returned")
        return str(payload["value"])

    def _ensure_source_client(self) -> str:
        redirect_uri = self._broker_redirect_uri()
        client = self._find_source_client()
        if client is None:
            configured_secret = os.environ.get(self.args.source_client_secret_env, "")
            secret = configured_secret or secrets.token_urlsafe(32)
            body = {
                "clientId": self.args.source_client_id,
                "name": "Vindegis broker",
                "description": "OIDC broker client used by the Vindegis realm",
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": False,
                "clientAuthenticatorType": "client-secret",
                "secret": secret,
                "standardFlowEnabled": True,
                "implicitFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "serviceAccountsEnabled": False,
                "redirectUris": [redirect_uri],
                "webOrigins": [],
            }
            self._say(
                "Creating source client %s in realm %s"
                % (self.args.source_client_id, self.args.source_realm)
            )
            if not self.dry_run:
                self._api("POST", self.source_path + "/clients", body=body)
            return secret

        client_uuid = str(client.get("id") or "")
        if not client_uuid:
            raise FederationError("source client has no id")
        redirects = list(client.get("redirectUris") or [])
        changed = False
        if redirect_uri not in redirects:
            redirects.append(redirect_uri)
            changed = True
        if client.get("publicClient") is not False:
            client["publicClient"] = False
            client["clientAuthenticatorType"] = "client-secret"
            changed = True
        if client.get("standardFlowEnabled") is not True:
            client["standardFlowEnabled"] = True
            changed = True
        if client.get("directAccessGrantsEnabled") is True:
            client["directAccessGrantsEnabled"] = False
            changed = True
        if changed:
            self._say(
                "Updating source client %s for the broker redirect"
                % self.args.source_client_id
            )
            if not self.dry_run:
                client["redirectUris"] = redirects
                self._api(
                    "PUT",
                    self.source_path + "/clients/" + _quote(client_uuid),
                    body=client,
                )
        configured_secret = os.environ.get(self.args.source_client_secret_env, "")
        if configured_secret:
            self._say("Using the configured source client secret")
            return configured_secret
        if self.dry_run:
            return "<existing-secret>"
        self._say("Reading the existing source client secret")
        return self._source_client_secret_value(client_uuid)

    def _ensure_idp(self, discovery: dict, secret: str) -> None:
        path = (
            self.target_path
            + "/identity-provider/instances/"
            + _quote(self.args.alias)
        )
        status, existing, _ = self._api("GET", path, allow_404=True)
        config = {
            "clientId": self.args.source_client_id,
            "clientSecret": secret,
            "issuer": discovery["issuer"],
            "authorizationUrl": discovery["authorization_endpoint"],
            "tokenUrl": discovery["token_endpoint"],
            "userInfoUrl": discovery.get("userinfo_endpoint", ""),
            "jwksUrl": discovery["jwks_uri"],
            "validateSignature": "true",
            "useJwksUrl": "true",
            "clientAuthMethod": "client_secret_post",
            "syncMode": self.args.sync_mode,
            "defaultScope": "openid profile email",
        }
        if existing and isinstance(existing.get("config"), dict):
            config = {**existing["config"], **config}
        body = {
            "alias": self.args.alias,
            "displayName": self.args.display_name or self.args.alias,
            "providerId": "oidc",
            "enabled": True,
            "trustEmail": self.args.trust_email,
            "storeToken": False,
            "linkOnly": False,
            "firstBrokerLoginFlowAlias": "first broker login",
            "config": config,
        }
        if status == 404:
            self._say(
                "Creating OIDC identity provider %s in realm %s"
                % (self.args.alias, self.args.realm)
            )
            if not self.dry_run:
                self._api(
                    "POST",
                    self.target_path + "/identity-provider/instances",
                    body=body,
                )
        else:
            self._say(
                "Updating OIDC identity provider %s in realm %s"
                % (self.args.alias, self.args.realm)
            )
            if not self.dry_run:
                self._api("PUT", path, body=body)

    def run(self) -> None:
        if self.args.realm == self.args.source_realm and self.server == self.source_server:
            raise FederationError("source and target realms must be different")
        self.token = self._admin_token()
        if not self._realm_exists(self.target_path):
            raise FederationError("target realm %s does not exist" % self.args.realm)
        if self.args.skip_source_client:
            secret = os.environ.get(self.args.source_client_secret_env, "")
            if not secret:
                raise FederationError(
                    "set %s when --skip-source-client is used"
                    % self.args.source_client_secret_env
                )
        else:
            if self.source_server != self.server:
                raise FederationError(
                    "source client management requires the same --server; "
                    "use --skip-source-client for an external Keycloak"
                )
            if not self._realm_exists(self.source_path):
                raise FederationError(
                    "source realm %s does not exist" % self.args.source_realm
                )
            secret = self._ensure_source_client()
        discovery = self._discovery()
        self._ensure_idp(discovery, secret)
        self._say("")
        self._say("Federation configured:")
        self._say("  target realm: %s" % self.args.realm)
        self._say("  source issuer: %s" % discovery["issuer"])
        self._say("  alias: %s" % self.args.alias)
        self._say("  sync mode: %s" % self.args.sync_mode)
        self._say("")
        self._say(
            "Passwords are validated by the source realm and are not copied. "
            "The target realm creates or updates the local user on first login."
        )
        self._say(
            "Next: add the identity provider to the target browser flow (or use "
            "the provider button), then map source groups/roles if needed."
        )


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Federate a source Keycloak realm into a Vindegis realm with OIDC "
            "brokering. Password hashes are never copied."
        )
    )
    parser.add_argument("--server", default=DEFAULT_SERVER, help="target Keycloak base URL")
    parser.add_argument(
        "--public-server",
        default=None,
        help="target browser-facing base URL (defaults to --server)",
    )
    parser.add_argument("--realm", default=DEFAULT_REALM, help="target realm")
    parser.add_argument("--source-realm", required=True, help="source realm")
    parser.add_argument("--source-server", default=None, help="source Keycloak base URL")
    parser.add_argument(
        "--source-public-server",
        default=None,
        help="source browser-facing base URL (defaults to --source-server)",
    )
    parser.add_argument(
        "--source-discovery",
        default="",
        help="explicit source discovery URL (useful when internal/public hosts differ)",
    )
    parser.add_argument("--alias", default=DEFAULT_ALIAS, help="identity provider alias")
    parser.add_argument("--display-name", default="", help="identity provider display name")
    parser.add_argument(
        "--source-client-id",
        default=DEFAULT_CLIENT_ID,
        help="source OIDC client id",
    )
    parser.add_argument(
        "--source-client-secret-env",
        default=DEFAULT_SOURCE_SECRET_ENV,
        help="environment variable holding an existing source client secret",
    )
    parser.add_argument(
        "--skip-source-client",
        action="store_true",
        help="do not create/update the source client (external Keycloak)",
    )
    parser.add_argument(
        "--sync-mode",
        choices=("IMPORT", "FORCE", "LEGACY"),
        default=DEFAULT_SYNC_MODE,
        help="Keycloak identity provider sync mode",
    )
    parser.add_argument(
        "--trust-email",
        action="store_true",
        help="trust the source realm's email verification",
    )
    parser.add_argument("--admin-user", default=DEFAULT_ADMIN_USER)
    parser.add_argument(
        "--admin-password-env",
        default=DEFAULT_ADMIN_PASSWORD_ENV,
        help="environment variable holding the master-realm admin password",
    )
    parser.add_argument("--dry-run", action="store_true", help="print actions only")
    args = parser.parse_args(argv)
    if args.public_server is None:
        args.public_server = args.server
    if args.source_server is None:
        args.source_server = args.server
    if args.source_public_server is None:
        args.source_public_server = args.source_server
    return args


def main(argv=None) -> int:
    args = _parse_args(argv)
    password = os.environ.get(args.admin_password_env, "")
    if not password:
        print(
            "error: set %s to the master-realm admin password"
            % args.admin_password_env,
            file=sys.stderr,
        )
        return 2
    try:
        Federator(args, password).run()
    except FederationError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
