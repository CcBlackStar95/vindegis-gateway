"""Rate limiting and TRUSTED_PROXIES checks.

The runners start a second gateway instance with a low limit and
TRUSTED_PROXIES=0.0.0.0/0, exposed as GW_RATE_BASE. Skipped when unset.
"""
import http.client
import json
import os
import time
import unittest
from urllib.parse import urlsplit

BASE = os.environ.get("GW_RATE_BASE")
CLIENT_A = "203.0.113.10"
CLIENT_B = "203.0.113.11"


def request(path, client_ip, timeout=5):
    parts = urlsplit(BASE)
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.request("GET", path, headers={"X-Forwarded-For": client_ip})
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def request_body(path, headers, timeout=5):
    parts = urlsplit(BASE)
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        body = response.read()
        return response.status, body
    finally:
        conn.close()


@unittest.skipUnless(BASE, "GW_RATE_BASE not set")
class RateLimitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deadline = time.time() + 60
        last = None
        while time.time() < deadline:
            try:
                if request("/healthz", CLIENT_A) == 200:
                    return
            except OSError as exc:
                last = exc
            time.sleep(0.5)
        raise RuntimeError(f"rate-limit gateway not healthy: {last}")

    def test_01_healthz_is_not_limited(self):
        statuses = [request("/healthz", "203.0.113.12") for _ in range(30)]
        self.assertTrue(all(status == 200 for status in statuses), statuses)

    def test_02_flood_is_throttled(self):
        statuses = [request("/echo/rate", CLIENT_A) for _ in range(20)]
        self.assertIn(200, statuses, statuses)
        self.assertIn(429, statuses, statuses)

    def test_03_real_client_ip_is_used(self):
        # A different X-Forwarded-For value (trusted proxy range) has its own
        # bucket despite client A being exhausted by the flood above.
        first = request("/echo/other", CLIENT_B)
        second = request("/echo/other", CLIENT_B)
        self.assertEqual((first, second), (200, 200))

    def test_05_trusted_forwarded_headers_are_honoured(self):
        # The direct peer is in TRUSTED_PROXIES, so the public scheme/host/port
        # are taken from the forwarded headers and the real client address is
        # restored from X-Forwarded-For.
        headers = {
            "X-Forwarded-For": "203.0.113.50",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "public.example",
            "X-Forwarded-Port": "443",
        }
        status, body = request_body("/echo/trusted", headers)
        self.assertEqual(status, 200)
        seen = json.loads(body.decode("utf-8"))["headers"]
        self.assertEqual(seen.get("x-forwarded-proto"), "https")
        self.assertEqual(seen.get("x-forwarded-host"), "public.example")
        self.assertEqual(seen.get("x-forwarded-port"), "443")
        self.assertEqual(seen.get("host"), "public.example")
        self.assertEqual(seen.get("x-real-ip"), "203.0.113.50")
        self.assertIn("203.0.113.50", seen.get("x-forwarded-for", ""))

    def test_04_bulk_route_is_limited(self):
        # limit_req is included in @gw_bulk as well: a fresh address still sees
        # both allowed and throttled requests on the bulk profile.
        statuses = [request("/bulk/rate", "203.0.113.13") for _ in range(20)]
        self.assertIn(200, statuses, statuses)
        self.assertIn(429, statuses, statuses)


if __name__ == "__main__":
    unittest.main(verbosity=2)
