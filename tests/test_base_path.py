import http.client
import os
import time
import unittest
from urllib.parse import parse_qs, urlsplit

BASE = os.environ.get("GW_BASEPATH", "http://127.0.0.1:8085")
_parts = urlsplit(BASE)
HOST = _parts.hostname or "127.0.0.1"
PORT = _parts.port or 8085


def request(path, headers=None, timeout=10):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        return response.status, {
            key.lower(): value for key, value in response.getheaders()
        }, data
    finally:
        conn.close()


class BasePathTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deadline = time.time() + 90
        last = None
        while time.time() < deadline:
            try:
                status, _, body = request("/healthz", timeout=2)
                if status == 200 and body.strip() == b"ok":
                    return
            except OSError as exc:
                last = exc
            time.sleep(0.5)
        raise RuntimeError(f"base-path gateway did not become healthy: {last}")

    def test_strip_prefix_redirect_includes_base_path(self):
        status, headers, _ = request("/login", {"Host": "gateway.test"})
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/proxy-gateway/login/")

    def test_login_redirect_uri_includes_base_path(self):
        status, headers, _ = request("/login/x", {
            "Host": "gateway.test",
            "Sec-Fetch-Mode": "navigate",
            "Accept": "text/html",
        })
        self.assertEqual(status, 302)
        location = headers.get("location", "")
        query = parse_qs(urlsplit(location).query)
        self.assertEqual(
            query.get("redirect_uri"),
            ["http://gateway.test/proxy-gateway/login/callback"],
        )
        cookie = headers.get("set-cookie", "")
        self.assertIn("login_oidc=", cookie)
        self.assertIn("Path=/proxy-gateway/login", cookie)

    def test_callback_path_is_recognized_under_base_path(self):
        status, headers, _ = request("/login/x", {
            "Host": "gateway.test",
            "Sec-Fetch-Mode": "navigate",
            "Accept": "text/html",
        })
        self.assertEqual(status, 302)
        state = parse_qs(urlsplit(headers["location"]).query)["state"][0]
        cookie = headers["set-cookie"].split(";", 1)[0]
        status, _, body = request(
            f"/login/callback?state={state}&code=fake",
            {"Host": "gateway.test", "Cookie": cookie},
        )
        self.assertNotEqual(status, 302)
        # The mock token endpoint returns 200 HTML for any UA other than the
        # configured KEYCLOAK_USER_AGENT, so a JSON error here proves the
        # decorator sent it on the back-channel token request.
        self.assertIn(b"unsupported_grant_type", body)
