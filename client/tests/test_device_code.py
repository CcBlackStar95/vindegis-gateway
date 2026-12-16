import asyncio
import tempfile
import unittest
from unittest import mock

from vindegis_client.bridge import DEVICE_GRANT, TokenEndpointError, TokenManager
from vindegis_client.config import BridgeConfig

TOKEN = "https://keycloak.example.com/realms/dev/protocol/openid-connect/token"
DEVICE = "https://keycloak.example.com/realms/dev/protocol/openid-connect/auth/device"


def _config(refresh_file=""):
    return BridgeConfig(
        gateway_ws_url="wss://gateway.example.com/tunnel",
        token_endpoint=TOKEN,
        client_id="vindegis-cli",
        use_device_code=True,
        refresh_token_file=refresh_file,
        token_refresh_margin=0,
    )


class DeviceCodeTests(unittest.TestCase):
    def test_config_derives_device_endpoint(self):
        self.assertEqual(_config().device_authorization_endpoint, DEVICE)

    def test_device_flow_polls_until_authorized_and_persists_refresh(self):
        calls = []

        def fake_post(url, fields, user_agent=""):
            calls.append((url, dict(fields)))
            if url == DEVICE:
                return {
                    "device_code": "device-1",
                    "user_code": "ABCD-EFGH",
                    "verification_uri": "https://keycloak/device",
                    "expires_in": 60,
                    "interval": 1,
                }
            if fields["grant_type"] == DEVICE_GRANT:
                if len([call for call in calls if call[0] == TOKEN]) == 1:
                    raise TokenEndpointError("authorization_pending", "pending")
                return {
                    "access_token": "access-1",
                    "refresh_token": "refresh-1",
                    "expires_in": 300,
                }
            raise AssertionError(f"unexpected token call {fields}")

        with tempfile.TemporaryDirectory() as directory:
            refresh_file = f"{directory}/refresh"
            with mock.patch("vindegis_client.bridge._post_form", fake_post), mock.patch(
                "vindegis_client.bridge.time.sleep"
            ):
                token = asyncio.run(TokenManager(_config(refresh_file)).get())

            self.assertEqual(token, "access-1")
            with open(refresh_file, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "refresh-1")
        self.assertEqual(calls[0][1]["code_challenge_method"], "S256")
        self.assertTrue(calls[0][1]["code_challenge"])
        self.assertEqual(calls[1][1]["grant_type"], DEVICE_GRANT)
        self.assertEqual(calls[1][1]["device_code"], "device-1")
        self.assertTrue(calls[1][1]["code_verifier"])

    def test_device_flow_reports_denial(self):
        def fake_post(url, fields, user_agent=""):
            if url == DEVICE:
                return {
                    "device_code": "device-1",
                    "user_code": "ABCD-EFGH",
                    "verification_uri": "https://keycloak/device",
                    "expires_in": 60,
                    "interval": 1,
                }
            raise TokenEndpointError("access_denied", "denied")

        with mock.patch("vindegis_client.bridge._post_form", fake_post), mock.patch(
            "vindegis_client.bridge.time.sleep"
        ):
            with self.assertRaisesRegex(RuntimeError, "denied"):
                asyncio.run(TokenManager(_config()).get())
