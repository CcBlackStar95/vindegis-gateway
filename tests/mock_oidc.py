#!/usr/bin/env python3
"""Minimal OIDC discovery + JWKS server for the gateway tests.

Serves the issuer `http://mock-oidc:8080` (the docker network alias) so the
gateway can fetch discovery and the JWKS exactly as it would from Keycloak.
Tokens are pre-signed fixtures; no private key is needed here.
"""
import base64
import json
import os
import pathlib
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PORT = 8080
ISSUER = "http://mock-oidc:8080"
# Optional WAF simulation. When set, the token endpoint rejects every other
# User-Agent with a 200 HTML page. Only the gateway suite's mock is started
# with it (the base-path gateway sends this UA); the topology and Motor stacks
# reuse this script with urllib-based clients and leave it unset.
TOKEN_REQUIRED_UA = os.environ.get("MOCK_OIDC_TOKEN_USER_AGENT", "")
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": ISSUER + "/auth",
    "token_endpoint": ISSUER + "/token",
    "introspection_endpoint": ISSUER + "/introspect",
    "jwks_uri": ISSUER + "/jwks",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
    "scopes_supported": ["openid", "email", "profile"],
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "mock-oidc"

    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/.well-known/openid-configuration":
            self._json(DISCOVERY)
        elif path == "/jwks":
            self._json(json.loads((FIXTURES / "jwks.json").read_text(encoding="utf-8")))
        elif path == "/healthz":
            self._json({"status": "ok"})
        else:
            self._json({"error": "not_found"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/introspect":
            length = int(self.headers.get("Content-Length") or 0)
            params = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            token = params.get("token", [""])[0]
            active = True
            try:
                segment = token.split(".")[1]
                payload = json.loads(
                    base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
                if payload.get("jti") == "revoked":
                    active = False
            except Exception:
                active = False
            self._json({"active": active})
            return
        # Keycloak's token path is <issuer>/protocol/openid-connect/token; the
        # discovery document below advertises /token for older tests.
        if path not in ("/token", "/protocol/openid-connect/token"):
            self._json({"error": "not_found"}, 404)
            return
        if TOKEN_REQUIRED_UA and self.headers.get("User-Agent") != TOKEN_REQUIRED_UA:
            body = b"<html><body>blocked by waf</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        length = int(self.headers.get("Content-Length") or 0)
        params = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        grant = params.get("grant_type", [""])[0]
        if grant == "password":
            if not params.get("username") or not params.get("password"):
                self._json({"error": "invalid_grant"}, 400)
                return
        elif grant == "refresh_token":
            if params.get("refresh_token", [""])[0] != "test-refresh-token":
                self._json({"error": "invalid_grant"}, 400)
                return
        else:
            self._json({"error": "unsupported_grant_type"}, 400)
            return
        tokens = json.loads((FIXTURES / "tokens.json").read_text(encoding="utf-8"))
        self._json({
            "access_token": tokens["valid"],
            "refresh_token": "test-refresh-token",
            "token_type": "Bearer",
            "expires_in": 300,
        })


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    print("mock oidc listening on", PORT, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
