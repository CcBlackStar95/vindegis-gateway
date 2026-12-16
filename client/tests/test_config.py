"""Unit tests for the packaged client configuration and public API."""

import os
import tempfile
import unittest

import vindegis_client
from vindegis_client import BridgeConfig, TunnelServer, start_tunnel
from vindegis_client.bridge import TokenManager
from vindegis_client.config import parse_services

GATEWAY = "wss://gateway.example.com/tunnel"
TOKEN_ENDPOINT = (
    "https://keycloak.example.com/realms/dev/protocol/openid-connect/token"
)


def auth_kwargs(**overrides):
    values = {
        "gateway_ws_url": GATEWAY,
        "token_endpoint": TOKEN_ENDPOINT,
        "client_id": "vindegis-cli",
        "username": "alice",
        "password": "secret",
        "allow_password_grant": True,
    }
    values.update(overrides)
    return values


class ServiceParsingTests(unittest.TestCase):
    def test_parses_valid_services(self):
        self.assertEqual(
            parse_services("mongo=27017, postgres=5432"),
            {"mongo": 27017, "postgres": 5432},
        )
        self.assertEqual(parse_services("mongo=27017"), {"mongo": 27017})

    def test_rejects_bad_entries(self):
        for raw in ("", ",,", "mongo", "mongo=x", "mongo=0", "mongo=70000", "=27017"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    parse_services(raw)

    def test_rejects_duplicate_local_ports(self):
        with self.assertRaisesRegex(ValueError, "duplicate local port"):
            parse_services("mongo=27017,other=27017")

    def test_config_rejects_duplicate_mapping_ports(self):
        with self.assertRaisesRegex(ValueError, "duplicate local port"):
            BridgeConfig(services={"mongo": 27017, "other": 27017}, **auth_kwargs())


class ConfigValidationTests(unittest.TestCase):
    def test_requires_gateway_url(self):
        with self.assertRaisesRegex(ValueError, "GATEWAY_WS_URL"):
            BridgeConfig(**auth_kwargs(gateway_ws_url="http://gateway/tunnel"))

    def test_requires_token_endpoint_and_client_id(self):
        with self.assertRaisesRegex(ValueError, "KEYCLOAK_TOKEN_URL"):
            BridgeConfig(**auth_kwargs(token_endpoint=""))
        with self.assertRaisesRegex(ValueError, "KEYCLOAK_CLIENT_ID"):
            BridgeConfig(**auth_kwargs(client_id=""))

    def test_requires_credentials_unless_no_auth(self):
        with self.assertRaisesRegex(ValueError, "USERNAME"):
            BridgeConfig(**auth_kwargs(username="", password=""))
        config = BridgeConfig(**auth_kwargs(username="", password="", allow_no_auth=True))
        self.assertTrue(config.allow_no_auth)

    def test_password_grant_is_disabled_by_default(self):
        kwargs = auth_kwargs()
        kwargs.pop("allow_password_grant")
        with self.assertRaisesRegex(ValueError, "ALLOW_PASSWORD_GRANT"):
            BridgeConfig(**kwargs)

    def test_password_grant_requires_the_explicit_flag(self):
        config = BridgeConfig(**auth_kwargs())
        self.assertTrue(config.allow_password_grant)

    def test_refresh_token_is_an_alternative(self):
        config = BridgeConfig(
            **auth_kwargs(username="", password="", refresh_token="refresh")
        )
        self.assertEqual(config.refresh_token, "refresh")

    def test_rejects_bad_margin_and_bind(self):
        with self.assertRaisesRegex(ValueError, "TOKEN_REFRESH_MARGIN"):
            BridgeConfig(**auth_kwargs(token_refresh_margin="soon"))
        with self.assertRaisesRegex(ValueError, "LOCAL_BIND"):
            BridgeConfig(**auth_kwargs(bind=""))
        with self.assertRaisesRegex(ValueError, "MAX_FRAME_BYTES"):
            BridgeConfig(**auth_kwargs(max_frame_bytes=1024))
        with self.assertRaisesRegex(ValueError, "MAX_FRAME_BYTES"):
            BridgeConfig(**auth_kwargs(max_frame_bytes=999 * 1024 * 1024))
        with self.assertRaisesRegex(ValueError, "MAX_FRAME_BYTES"):
            BridgeConfig(**auth_kwargs(max_frame_bytes="huge"))

    def test_normalises_gateway_url_and_services(self):
        config = BridgeConfig(
            services={"mongo": "27017"}, **auth_kwargs(gateway_ws_url=GATEWAY + "/")
        )
        self.assertEqual(config.gateway_ws_url, GATEWAY)
        self.assertEqual(config.services, {"mongo": 27017})
        self.assertEqual(config.log_level, "INFO")


class EnvironmentTests(unittest.TestCase):
    def test_env_defaults(self):
        config = BridgeConfig.from_env(
            {"GATEWAY_WS_URL": "ws://localhost:8080/tunnel", "ALLOW_NO_AUTH": "true"}
        )
        self.assertEqual(config.services, {"mongo": 27017})
        self.assertEqual(config.bind, "127.0.0.1")
        self.assertEqual(config.token_refresh_margin, 60)
        self.assertTrue(config.allow_no_auth)
        self.assertEqual(config.max_frame_bytes, 64 * 1024 * 1024)
        self.assertEqual(config.log_level, "INFO")

    def test_env_services_and_auth(self):
        config = BridgeConfig.from_env(
            {
                "GATEWAY_WS_URL": GATEWAY,
                "TUNNEL_SERVICES": "mongo=27017,postgres=5432",
                "KEYCLOAK_TOKEN_URL": TOKEN_ENDPOINT,
                "KEYCLOAK_CLIENT_ID": "vindegis-cli",
                "USERNAME": "alice",
                "PASSWORD": "secret",
                "ALLOW_PASSWORD_GRANT": "1",
                "LOCAL_BIND": "127.0.0.1",
                "TOKEN_REFRESH_MARGIN": "45",
                "LOG_LEVEL": "debug",
            }
        )
        self.assertEqual(config.services, {"mongo": 27017, "postgres": 5432})
        self.assertEqual(config.bind, "127.0.0.1")
        self.assertEqual(config.token_refresh_margin, 45)
        self.assertEqual(config.log_level, "DEBUG")
        self.assertTrue(config.allow_password_grant)

    def test_env_password_grant_is_opt_in(self):
        base = {
            "GATEWAY_WS_URL": GATEWAY,
            "KEYCLOAK_TOKEN_URL": TOKEN_ENDPOINT,
            "KEYCLOAK_CLIENT_ID": "vindegis-cli",
            "USERNAME": "alice",
            "PASSWORD": "secret",
        }
        with self.assertRaisesRegex(ValueError, "ALLOW_PASSWORD_GRANT"):
            BridgeConfig.from_env(base)
        config = BridgeConfig.from_env({**base, "ALLOW_PASSWORD_GRANT": "1"})
        self.assertTrue(config.allow_password_grant)

    def test_env_rejects_bad_services_and_missing_auth(self):
        with self.assertRaises(ValueError):
            BridgeConfig.from_env(
                {"GATEWAY_WS_URL": GATEWAY, "TUNNEL_SERVICES": "mongo=27017,mongo=27017"}
            )
        with self.assertRaises(ValueError):
            BridgeConfig.from_env({"GATEWAY_WS_URL": GATEWAY})


class PublicApiTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(vindegis_client.__version__, "0.1.0")

    def test_start_tunnel_returns_tunnel_server_with_safe_defaults(self):
        tunnel = start_tunnel(**auth_kwargs())
        self.assertIsInstance(tunnel, TunnelServer)
        self.assertEqual(tunnel.config.bind, "127.0.0.1")
        self.assertEqual(tunnel.config.services, {"mongo": 27017})
        self.assertEqual(tunnel.config.token_refresh_margin, 60)
        self.assertFalse(tunnel.config.allow_no_auth)

    def test_start_tunnel_supports_no_auth(self):
        tunnel = start_tunnel(gateway_ws_url=GATEWAY, allow_no_auth=True)
        self.assertIsInstance(tunnel, TunnelServer)
        self.assertTrue(tunnel.config.allow_no_auth)
        self.assertEqual(tunnel.config.bind, "127.0.0.1")


class TokenPersistenceTest(unittest.TestCase):
    def test_rotated_refresh_token_is_persisted_and_reloaded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "refresh")
            config = BridgeConfig(**auth_kwargs(
                refresh_token="old", refresh_token_file=path))
            manager = TokenManager(config)
            manager._store({
                "access_token": "access",
                "refresh_token": "rotated",
                "expires_in": 60,
            })
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "rotated")
            self.assertEqual(TokenManager(config).refresh, "rotated")

    def test_rotated_refresh_token_without_file_is_kept_and_warned(self):
        config = BridgeConfig(**auth_kwargs(refresh_token="old"))
        manager = TokenManager(config)
        with self.assertLogs("client-bridge", level="WARNING") as logs:
            manager._store({
                "access_token": "access",
                "refresh_token": "rotated",
                "expires_in": 60,
            })
        self.assertEqual(manager.refresh, "rotated")
        self.assertTrue(any("REFRESH_TOKEN_FILE" in line for line in logs.output))

    def test_refresh_token_file_must_not_be_a_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "REFRESH_TOKEN_FILE"):
                BridgeConfig(**auth_kwargs(refresh_token_file=directory))


if __name__ == "__main__":
    unittest.main()
