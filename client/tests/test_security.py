"""Security regressions for the local client bridge.

These tests lock in the confirmed fixes (loopback bind, cleartext transport
rejection, service-name validation).
"""
import unittest

from vindegis_client import start_tunnel
from vindegis_client.config import BridgeConfig


def _env(**overrides):
    env = {
        "GATEWAY_WS_URL": "wss://gateway/tunnel",
        "KEYCLOAK_TOKEN_URL": "https://keycloak/token",
        "KEYCLOAK_CLIENT_ID": "vindegis-cli",
        "USERNAME": "alice",
        "PASSWORD": "secret",
        "ALLOW_PASSWORD_GRANT": "1",
    }
    env.update(overrides)
    return env


class ClientSecurityRegressionTest(unittest.TestCase):
    def test_public_api_defaults_to_loopback(self):
        server = start_tunnel(gateway_ws_url="ws://gateway/tunnel", allow_no_auth=True)
        self.assertEqual(server.config.bind, "127.0.0.1")

    def test_from_env_defaults_to_loopback(self):
        """The CLI path must not default to an off-host listener."""
        self.assertEqual(BridgeConfig.from_env(_env()).bind, "127.0.0.1")

    def test_password_grant_requires_an_explicit_opt_in(self):
        env = _env()
        env.pop("ALLOW_PASSWORD_GRANT")
        with self.assertRaisesRegex(ValueError, "ALLOW_PASSWORD_GRANT"):
            BridgeConfig.from_env(env)

    def test_non_loopback_bind_requires_an_explicit_opt_in(self):
        with self.assertRaisesRegex(ValueError, "ALLOW_NON_LOOPBACK_BIND"):
            BridgeConfig(
                gateway_ws_url="ws://gateway/tunnel",
                allow_no_auth=True,
                bind="0.0.0.0",
            )
        config = BridgeConfig(
            gateway_ws_url="ws://gateway/tunnel",
            allow_no_auth=True,
            bind="0.0.0.0",
            allow_non_loopback_bind=True,
        )
        self.assertEqual(config.bind, "0.0.0.0")

    def test_cleartext_gateway_url_is_rejected_when_auth_is_enabled(self):
        """A bearer token must not be sent over ws:// by default."""
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="ws://gateway/tunnel",
                token_endpoint="https://keycloak/token",
                client_id="vindegis-cli",
                username="alice",
                password="secret",
                allow_password_grant=True,
            )

    def test_cleartext_token_endpoint_is_rejected(self):
        """The password grant must not be sent over http:// by default."""
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="wss://gateway/tunnel",
                token_endpoint="http://keycloak/token",
                client_id="vindegis-cli",
                username="alice",
                password="secret",
                allow_password_grant=True,
            )

    def test_service_names_cannot_change_the_websocket_path(self):
        """`../`/`?`/CRLF in a service name must be rejected."""
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="ws://gateway/tunnel",
                services={"../echo": 1234},
                allow_no_auth=True,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
