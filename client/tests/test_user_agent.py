import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from vindegis_client.bridge import TokenEndpointError, _post_form
from vindegis_client.config import BridgeConfig


class _Handler(BaseHTTPRequestHandler):
    seen = {}
    status = 200
    body = b"{}"
    content_type = "application/json"

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        type(self).seen["user_agent"] = self.headers.get("User-Agent")
        self.send_response(type(self).status)
        self.send_header("Content-Type", type(self).content_type)
        self.send_header("Content-Length", str(len(type(self).body)))
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, *args):  # noqa: A003 - silence test server
        return


class UserAgentTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/token"
        _Handler.seen = {}
        _Handler.status = 200
        _Handler.body = b"{}"
        _Handler.content_type = "application/json"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_post_form_sends_configured_user_agent(self):
        _post_form(self.url, {"a": "b"}, "python-requests/2.32.5")
        self.assertEqual(_Handler.seen["user_agent"], "python-requests/2.32.5")

    def test_post_form_explains_a_blocked_user_agent(self):
        _Handler.status = 403
        _Handler.body = b"<html>blocked by waf</html>"
        _Handler.content_type = "text/html"
        with self.assertRaises(TokenEndpointError) as ctx:
            _post_form(self.url, {"a": "b"}, "vindegis-client")
        self.assertIn("USER_AGENT", str(ctx.exception))

    def test_config_rejects_a_newline_in_user_agent(self):
        with self.assertRaises(ValueError):
            BridgeConfig(gateway_ws_url="wss://gateway.example/tunnel", user_agent="a\r\nb")


    def test_config_rejects_control_characters_in_user_agent(self):
        for value in ("ua\x00x", "ua\x1bx", "ua\x7fx"):
            with self.assertRaises(ValueError):
                BridgeConfig(
                    gateway_ws_url="wss://gateway.example/tunnel", user_agent=value
                )

    def test_config_rejects_an_oversized_user_agent(self):
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="wss://gateway.example/tunnel",
                user_agent="a" * 513,
            )

    def test_config_rejects_credentials_in_urls(self):
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="wss://user:pass@gateway.example/tunnel"
            )
        with self.assertRaises(ValueError):
            BridgeConfig(
                gateway_ws_url="wss://gateway.example/tunnel",
                token_endpoint="https://user:pass@idp.example/token",
            )
        with self.assertRaises(ValueError):
            BridgeConfig(gateway_ws_url="wss://gateway.example/tunnel?x=1")

    def test_post_form_sanitizes_error_details(self):
        _Handler.status = 400
        _Handler.content_type = "application/json"
        _Handler.body = (
            b'{"error":"invalid_grant","error_description":"line1\\nFAKE"}'
        )
        with self.assertRaises(TokenEndpointError) as ctx:
            _post_form(self.url, {"a": "b"}, "vindegis-client")
        message = str(ctx.exception)
        self.assertNotIn("\n", message)
        self.assertIn("invalid_grant", message)
