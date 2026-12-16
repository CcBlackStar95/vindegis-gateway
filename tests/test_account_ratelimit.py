"""Authenticated per-account/per-route rate limiting.

The runners start an extra authenticated gateway with ACCOUNT_RATE_LIMIT_RPS=2,
exposed as GW_ACCOUNT_BASE. Skipped when unset.
"""
import http.client
import os
import time
import unittest
from urllib.parse import urlsplit

import support

BASE = os.environ.get("GW_ACCOUNT_BASE")
TOKENS = support.load_tokens()


def request(path, token, timeout=5):
    parts = urlsplit(BASE)
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        body = response.read()
        headers = {k.lower(): v for k, v in response.getheaders()}
        return response.status, headers, body
    finally:
        conn.close()


@unittest.skipUnless(BASE, "GW_ACCOUNT_BASE not set")
class AccountRateLimitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deadline = time.time() + 60
        last = None
        while time.time() < deadline:
            try:
                if request("/healthz", TOKENS["valid"])[0] == 200:
                    return
            except OSError as exc:
                last = exc
            time.sleep(0.5)
        raise RuntimeError(f"account-limit gateway not healthy: {last}")

    def test_01_per_account_per_route_buckets(self):
        statuses = []
        limited = None
        for _ in range(30):
            status, headers, body = request("/echo/account-flood", TOKENS["valid"])
            statuses.append(status)
            if status == 429 and limited is None:
                limited = (headers, body)
        self.assertIn(200, statuses, statuses)
        self.assertIn(429, statuses, statuses)

        headers, body = limited
        self.assertEqual(headers.get("retry-after"), "1")
        payload = support.json_body(body)
        self.assertEqual(payload.get("error"), "rate_limited")
        self.assertEqual(payload.get("error_description"), "per-account rate limit exceeded")

        # A different route has its own bucket for the same verified identity.
        status, _, _ = request("/bulk/account-route", TOKENS["valid"])
        self.assertEqual(status, 200)

        # A different verified subject has its own bucket on the same route.
        status, _, _ = request("/echo/account-other", TOKENS["no_role"])
        self.assertEqual(status, 200)

    def test_02_strict_route_overrides_global(self):
        # Start a fresh 1-second fixed window for this route.
        time.sleep(1.1)
        first, _, _ = request("/rl/strict/strict-1", TOKENS["valid"])
        self.assertEqual(first, 200)

        second, headers, body = request("/rl/strict/strict-2", TOKENS["valid"])
        self.assertEqual(second, 429)
        self.assertEqual(headers.get("retry-after"), "1")
        payload = support.json_body(body)
        self.assertEqual(payload.get("error"), "rate_limited")

        # The same verified identity keeps an independent bucket per route.
        other, _, _ = request("/bulk/strict-other", TOKENS["valid"])
        self.assertEqual(other, 200)

    def test_03_loose_route_allows_more_than_global(self):
        # Global is 2; the route override must allow more in the same window.
        time.sleep(1.1)
        statuses = [request("/rl/loose/loose-%d" % i, TOKENS["valid"])[0]
                    for i in range(6)]
        self.assertGreaterEqual(statuses.count(200), 4, statuses)

    def test_04_off_route_disables_account_bucket(self):
        # rps=0 disables the per-account bucket; the IP limiter still applies.
        time.sleep(1.1)
        statuses = [request("/rl/off/off-%d" % i, TOKENS["valid"])[0]
                    for i in range(6)]
        self.assertGreaterEqual(statuses.count(200), 5, statuses)


if __name__ == "__main__":
    unittest.main(verbosity=2)
