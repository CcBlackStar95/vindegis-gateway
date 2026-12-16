import asyncio
import base64
import contextlib
import hashlib
import socket
import threading
import time
import unittest
import urllib.parse
import urllib.request
from unittest import mock

from vindegis_client.bridge import (
    TokenManager,
    _authorization_url,
    _pkce_pair,
)
from vindegis_client.config import BridgeConfig

TOKEN = "https://keycloak.example.com/realms/dev/protocol/openid-connect/token"
AUTH = "https://keycloak.example.com/realms/dev/protocol/openid-connect/auth"
REDIRECT = "http://127.0.0.1:8765/callback"


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _config(port=8765, **overrides):
    values = {
        "gateway_ws_url": "wss://gateway.example.com/tunnel",
        "token_endpoint": TOKEN,
        "client_id": "vindegis-cli",
        "use_loopback_pkce": True,
        "redirect_uri": f"http://127.0.0.1:{port}/callback",
        "callback_timeout": 3,
        "token_refresh_margin": 0,
    }
    values.update(overrides)
    return BridgeConfig(**values)


class LoopbackConfigTests(unittest.TestCase):
    def test_derives_authorization_endpoint_and_redirect(self):
        config = _config()
        self.assertEqual(config.authorization_endpoint, AUTH)
        self.assertEqual(config.redirect_uri, REDIRECT)

    def test_rejects_mixed_interactive_flows(self):
        with self.assertRaisesRegex(ValueError, "only one"):
            _config(use_device_code=True)

    def test_rejects_non_loopback_redirect(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            _config(redirect_uri="http://example.com:8765/callback")

    def test_env_reads_loopback_settings(self):
        config = BridgeConfig.from_env(
            {
                "GATEWAY_WS_URL": "wss://gateway.example.com/tunnel",
                "KEYCLOAK_TOKEN_URL": TOKEN,
                "KEYCLOAK_CLIENT_ID": "vindegis-cli",
                "USE_LOOPBACK_PKCE": "1",
                "OAUTH_REDIRECT_URI": "http://127.0.0.1:8765/oauth/callback",
                "OAUTH_CALLBACK_TIMEOUT": "42",
            }
        )
        self.assertTrue(config.use_loopback_pkce)
        self.assertEqual(config.redirect_uri, "http://127.0.0.1:8765/oauth/callback")
        self.assertEqual(config.callback_timeout, 42)


class PkceTests(unittest.TestCase):
    def test_challenge_is_s256_of_verifier(self):
        verifier, challenge = _pkce_pair()
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        self.assertEqual(challenge, expected)

    def test_authorization_url_contains_pkce_and_state(self):
        config = _config()
        url = _authorization_url(config, "state-1", "challenge-1")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["redirect_uri"], [config.redirect_uri])
        self.assertEqual(query["code_challenge"], ["challenge-1"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["state"], ["state-1"])


class LoopbackFlowTests(unittest.TestCase):
    def _run_flow(self, callback_query):
        port = _free_port()
        config = _config(port=port)
        seen = {}

        def fake_post(url, fields, user_agent=""):
            seen["token_url"] = url
            seen["fields"] = dict(fields)
            return {
                "access_token": "access-1",
                "refresh_token": "refresh-1",
                "expires_in": 300,
            }

        def fake_browser(url):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            seen["challenge"] = query["code_challenge"][0]
            callback = (
                f"http://127.0.0.1:{port}/callback?"
                + urllib.parse.urlencode(callback_query(query))
            )

            def hit():
                time.sleep(0.05)
                with contextlib.suppress(Exception):
                    with urllib.request.urlopen(callback, timeout=2) as response:
                        response.read()

            threading.Thread(target=hit, daemon=True).start()
            return True

        with mock.patch(
            "vindegis_client.bridge._post_form", fake_post
        ), mock.patch(
            "vindegis_client.bridge._open_browser", fake_browser
        ):
            token = asyncio.run(TokenManager(config).get())
        return token, seen

    def test_exchanges_code_and_verifier(self):
        def callback(query):
            return {
                "code": "code-1",
                "state": query["state"][0],
            }

        token, seen = self._run_flow(callback)
        self.assertEqual(token, "access-1")
        self.assertEqual(seen["fields"]["grant_type"], "authorization_code")
        self.assertEqual(seen["fields"]["code"], "code-1")
        self.assertEqual(seen["fields"]["client_id"], "vindegis-cli")
        verifier = seen["fields"]["code_verifier"]
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        self.assertEqual(seen["challenge"], expected)

    def test_reports_authorization_error(self):
        def callback(query):
            return {
                "error": "access_denied",
                "error_description": "denied",
                "state": query["state"][0],
            }

        with self.assertRaisesRegex(RuntimeError, "denied"):
            self._run_flow(callback)

    def test_rejects_state_mismatch(self):
        def callback(query):
            return {
                "code": "code-1",
                "state": "wrong-state",
            }

        with self.assertRaisesRegex(RuntimeError, "state mismatch"):
            self._run_flow(callback)


if __name__ == "__main__":
    unittest.main()
