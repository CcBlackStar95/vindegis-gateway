"""End-to-end checks against a running gateway container.

Run with:

    python -m unittest discover -s tests -vv

The gateway, mock upstream and mock OIDC are started by tests/run.ps1 or
tests/run.sh.
"""
import hashlib
import json
import os
import shutil
import subprocess
import time
import unittest

import support

TOKENS = support.load_tokens()

ALLOWED_ORIGIN = "https://app.example.com"
FOREIGN_ORIGIN = "https://evil.example"


def auth(token="valid"):
    return {"Authorization": "Bearer " + TOKENS[token]}


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.wait_for_gateway()
        # Prime the known-kid cache with a successful verification so the
        # invalid-token matrix below does not consume the unknown-kid budget.
        # Retry: the mock OIDC may still be starting.
        deadline = time.time() + 60
        last = None
        while time.time() < deadline:
            status, _, body = support.http_request("GET", "/echo/prime", auth())
            if status == 200:
                return
            last = (status, body[:200])
            time.sleep(0.5)
        raise RuntimeError(f"authenticated prime failed: {last}")

    def metrics(self):
        container = os.environ.get("GW_CONTAINER", "gw-gateway")
        result = subprocess.run(
            ["docker", "exec", container, "wget", "-qO-",
             "http://127.0.0.1:8080/metrics"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return support.json_body(result.stdout.encode())

    def wait_for_active_streams(self, expected, timeout=10):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = self.metrics()["active_streams"]
            if last == expected:
                return
            time.sleep(0.2)
        self.fail(f"active_streams did not return to {expected} (last {last})")

    # --- basics -----------------------------------------------------------

    def test_01_healthz(self):
        status, _, body = support.http_request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(body.strip(), b"ok")

    def test_02_unknown_route(self):
        status, headers, body = support.http_request("GET", "/nope")
        self.assertEqual(status, 404)
        self.assertEqual(support.json_body(body)["error"], "not_found")
        self.assertIn("application/json", headers.get("content-type", ""))

    def test_05_untrusted_forwarded_headers_are_ignored(self):
        # With no TRUSTED_PROXIES, a client cannot spoof the public scheme,
        # host or port through X-Forwarded-*; the upstream sees the connection
        # values and the real client address.
        headers = auth()
        headers.update(
            {
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "evil.example",
                "X-Forwarded-Port": "9999",
                "X-Forwarded-For": "198.51.100.7",
            }
        )
        status, _, body = support.http_request("GET", "/echo/forwarded", headers=headers)
        self.assertEqual(status, 200)
        seen = support.json_body(body)["headers"]
        self.assertEqual(seen.get("x-forwarded-proto"), "http")
        self.assertEqual(seen.get("x-forwarded-host"), f"{support.HOST}:{support.PORT}")
        # the gateway's own listening port, not the spoofed 9999 (the host port
        # mapping is outside the container and not visible here)
        self.assertEqual(seen.get("x-forwarded-port"), "8080")
        self.assertNotIn("198.51.100.7", seen.get("x-forwarded-for", ""))
        # X-Real-IP is the actual peer, never the spoofed forwarded address
        self.assertTrue(seen.get("x-real-ip"))
        self.assertNotEqual(seen.get("x-real-ip"), "198.51.100.7")

    def test_03_path_param_traversal(self):
        status, _, body = support.http_request("GET", "/echo/..;/admin", auth())
        self.assertEqual(status, 400)
        self.assertEqual(support.json_body(body)["error"], "bad_request")

    # --- authentication ---------------------------------------------------

    def test_10_identity_headers(self):
        status, _, body = support.http_request("GET", "/echo/hello?x=1", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/echo/hello?x=1")
        self.assertEqual(seen["headers"]["x-user"], "alice")
        self.assertIn("db-tunnel", seen["headers"]["x-roles"])
        self.assertTrue(seen["headers"]["authorization"].startswith("Bearer "))
        self.assertEqual(seen["headers"]["x-gateway-secret"], "test-upstream-secret")

    def test_11_identity_header_spoofing(self):
        headers = {"Authorization": "Bearer " + TOKENS["valid"],
                   "X-User": "mallory", "X-Gateway-Secret": "forged",
                   "X-Forwarded-Prefix": "/forged"}
        status, _, body = support.http_request("GET", "/echo/spoof", headers)
        self.assertEqual(status, 200)
        seen = support.json_body(body)["headers"]
        self.assertEqual(seen["x-user"], "alice")
        self.assertEqual(seen["x-gateway-secret"], "test-upstream-secret")
        self.assertNotIn("x-forwarded-prefix", seen)

    def test_12_cookie_credential_and_stripping(self):
        headers = {"Cookie": "auth_token=" + TOKENS["valid"] + "; theme=dark"}
        status, _, body = support.http_request("GET", "/echo/cookie", headers)
        self.assertEqual(status, 200)
        seen = support.json_body(body)["headers"]
        self.assertEqual(seen["x-user"], "alice")
        self.assertEqual(seen["cookie"], "theme=dark")
        self.assertTrue(seen["authorization"].startswith("Bearer "))

    def test_13_invalid_tokens(self):
        cases = {
            "no credentials": ({}, "unauthorized"),
            "expired": (auth("expired"), "invalid_token"),
            "wrong audience": (auth("wrong_audience"), "invalid_token"),
            "refresh token": (auth("refresh_type"), "invalid_token"),
            "bad signature": (auth("bad_signature"), "invalid_token"),
        }
        for name, (headers, expected) in cases.items():
            with self.subTest(case=name):
                status, _, body = support.http_request("GET", "/echo/auth", headers)
                self.assertEqual(status, 401, name)
                self.assertEqual(support.json_body(body)["error"], expected, name)

    def test_14_unknown_kid(self):
        status, _, body = support.http_request("GET", "/echo/kid", auth("unknown_kid"))
        self.assertEqual(status, 401)
        self.assertEqual(support.json_body(body)["error"], "invalid_token")

    def test_14a_introspection_denies_inactive_token(self):
        status, _, body = support.http_request("GET", "/echo/introspection", auth("inactive"))
        self.assertEqual(status, 401)
        self.assertEqual(support.json_body(body)["error"], "token_inactive")

    def test_14b_introspection_allows_active_token(self):
        status, _, _ = support.http_request("GET", "/echo/introspection-ok", auth())
        self.assertEqual(status, 200)

    # --- CORS -------------------------------------------------------------

    def test_20_preflight_allowed_origin(self):
        headers = {"Origin": ALLOWED_ORIGIN, "Access-Control-Request-Method": "GET"}
        status, response, _ = support.http_request("OPTIONS", "/echo", headers)
        self.assertEqual(status, 204)
        self.assertEqual(response.get("access-control-allow-origin"), ALLOWED_ORIGIN)
        self.assertEqual(response.get("access-control-allow-credentials"), "true")

    def test_21_preflight_foreign_origin(self):
        headers = {"Origin": FOREIGN_ORIGIN, "Access-Control-Request-Method": "GET"}
        status, _, body = support.http_request("OPTIONS", "/echo", headers)
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    # --- websocket handshake authentication ---------------------------------

    def test_30_ws_requires_credentials(self):
        status, _, body = support.ws_connect("/ws")
        self.assertEqual(status, 401)
        self.assertEqual(support.json_body(body)["error"], "unauthorized")

    def test_31_ws_requires_role(self):
        status, _, body = support.ws_connect("/ws", auth("no_role"))
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_32_ws_upgrade_and_echo(self):
        status, headers, ws = support.ws_connect("/ws", auth())
        self.assertEqual(status, 101)
        self.assertEqual(headers.get("upgrade"), "websocket")
        self.addCleanup(ws.close)
        ws.send_text("hello tunnel")
        ws.expect(0x1, b"hello tunnel")
        ws.send_binary(b"\x00\x01\x02")
        ws.expect(0x2, b"\x00\x01\x02")

    def test_33_ws_only_route_rejects_plain_http(self):
        status, _, body = support.http_request("GET", "/ws", auth())
        self.assertEqual(status, 426)
        self.assertEqual(support.json_body(body)["error"], "upgrade_required")

    def test_34_shared_prefix_plain_and_upgrade(self):
        status, _, body = support.http_request("GET", "/both/plain", auth())
        self.assertEqual(status, 200)
        self.assertEqual(support.json_body(body)["path"], "/both/plain")

        status, _, ws = support.ws_connect("/both/socket", auth())
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)
        ws.send_text("both")
        ws.expect(0x1, b"both")

    def test_34a_mixed_route_strips_prefix_for_http_and_upgrade(self):
        status, _, body = support.http_request("GET", "/mixed/plain", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/plain")
        self.assertEqual(seen["http_version"], "HTTP/1.0")

        status, headers, ws = support.ws_connect("/mixed/socket", auth())
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)
        self.assertEqual(headers.get("x-mock-path"), "/socket")
        self.assertEqual(headers.get("x-mock-upgrade").lower(), "websocket")
        self.assertIn("upgrade", headers.get("x-mock-connection").lower())
        ws.send_text("mixed")
        ws.expect(0x1, b"mixed")

    # --- per-service tunnel authorization -----------------------------------

    def test_34b_tunnel_requires_service_role(self):
        # db-tunnel alone opens the envelope but not a specific service
        status, _, body = support.ws_connect("/tunnel/mongo", auth("tunnel_only"))
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_34c_tunnel_allows_matching_service_role(self):
        status, _, ws = support.ws_connect("/tunnel/mongo", auth())
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)
        ws.send_text("mongo")
        ws.expect(0x1, b"mongo")

    def test_34d_tunnel_denies_other_service(self):
        # the same identity is not automatically allowed on every service
        status, _, body = support.ws_connect("/tunnel/redis", auth())
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_34e_tunnel_allows_other_service_with_its_role(self):
        status, _, ws = support.ws_connect("/tunnel/redis", auth("service_redis"))
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)
        ws.send_text("redis")
        ws.expect(0x1, b"redis")

    def test_34f_tunnel_requires_a_service_segment(self):
        status, _, body = support.ws_connect("/tunnel", auth())
        self.assertEqual(status, 400)
        self.assertEqual(support.json_body(body)["error"], "bad_request")

    def test_35_upgrade_refused_on_s3_route(self):
        status, _, body = support.ws_connect("/store/key", auth())
        self.assertEqual(status, 400)
        self.assertEqual(support.json_body(body)["error"], "bad_request")

    def test_36_s3_path_mapping(self):
        status, _, body = support.http_request("GET", "/store/a/b", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/testbucket/a/b")
        # S3 routes present the configured endpoint authority (including a
        # non-default port), which is also what SigV4 signs.
        self.assertEqual(seen["headers"]["host"], "mock-upstream:9000")
        # the gateway secret is for gateway-owned upstreams, not external S3
        self.assertNotIn("x-gateway-secret", seen["headers"])

    def test_36a_signed_s3_hashes_body_and_strips_client_amz_headers(self):
        status, _, body = support.http_request("GET", "/store-signed/hello", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/testbucket/hello")
        headers = seen["headers"]
        self.assertTrue(headers["authorization"].startswith(
            "AWS4-HMAC-SHA256 Credential=test-access/"))
        self.assertEqual(headers["x-amz-content-sha256"],
                         hashlib.sha256(b"").hexdigest())
        self.assertIn("x-amz-date", headers)
        self.assertNotIn("x-gateway-secret", headers)

        payload = b"0123456789abcdef" * 4096
        headers = dict(auth(), **{"x-amz-acl": "public-read"})
        status, _, body = support.http_request(
            "PUT", "/store-signed/upload", headers, body=payload)
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/testbucket/upload")
        headers = seen["headers"]
        self.assertEqual(headers["x-amz-content-sha256"],
                         hashlib.sha256(payload).hexdigest())
        self.assertNotIn("x-amz-acl", headers)
        self.assertEqual(seen["body"], payload.decode())

    def test_37_strip_prefix(self):
        status, _, body = support.http_request("GET", "/strip/deep/path?x=1", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/deep/path?x=1")
        # strip_prefix alone must not opt into the app_subpath behaviour
        self.assertNotIn("x-forwarded-prefix", seen["headers"])

        status, _, body = support.http_request("GET", "/strip/", auth())
        self.assertEqual(status, 200)
        self.assertEqual(support.json_body(body)["path"], "/")

    def _strip_redirect(self, location, status=302):
        return self._redirect("/strip/redirect", location, status)

    def test_37a_strip_prefix_rewrites_local_redirect(self):
        status, headers, _ = self._strip_redirect("/login?next=%2Fstrip")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), "/strip/login?next=%2Fstrip")

    def test_37b_strip_prefix_rewrites_same_host_absolute_redirects(self):
        cases = {
            "upstream": ("http://mock-upstream:9000/dashboard?tab=1",
                         "/strip/dashboard?tab=1"),
            "request": (f"http://{support.HOST}:{support.PORT}/account", "/strip/account"),
        }
        for label, (location, expected) in cases.items():
            with self.subTest(case=label):
                status, headers, _ = self._strip_redirect(location)
                self.assertEqual(status, 302)
                self.assertEqual(headers.get("location"), expected)

    def test_37c_strip_prefix_leaves_external_redirect(self):
        location = ("https://keycloak.example.com/realms/r/protocol/openid-connect/auth"
                    "?client_id=gw")
        status, headers, _ = self._strip_redirect(location)
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), location)

    def test_37d_strip_prefix_does_not_double_prefix(self):
        status, headers, _ = self._strip_redirect("/strip/already?x=1")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), "/strip/already?x=1")

    def test_37e_strip_prefix_exact_prefix_redirects_with_trailing_slash(self):
        status, headers, _ = support.http_request("GET", "/strip")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/strip/")

    def test_37f_strip_prefix_exact_prefix_preserves_query(self):
        status, headers, _ = support.http_request("GET", "/strip?x=1&next=%2Fdeep%3Fa%3Db")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/strip/?x=1&next=%2Fdeep%3Fa%3Db")

    def test_37g_exact_prefix_without_strip_prefix_does_not_redirect(self):
        status, _, body = support.http_request("GET", "/echo", auth())
        self.assertEqual(status, 200)
        self.assertEqual(support.json_body(body)["path"], "/echo")

    # --- app-native sub-path mode ------------------------------------------

    def _redirect(self, path, location, status=302):
        headers = dict(auth())
        headers["X-Mock-Redirect"] = location
        headers["X-Mock-Redirect-Status"] = str(status)
        return support.http_request("GET", path, headers)

    def _app_redirect(self, location, status=302):
        return self._redirect("/app/redirect", location, status)

    def test_39_app_subpath_strips_and_sets_prefix(self):
        status, _, body = support.http_request("GET", "/app/deep/path?x=1", auth())
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/deep/path?x=1")
        self.assertEqual(seen["headers"]["x-forwarded-prefix"], "/app")

    def test_39a_app_subpath_rewrites_local_redirect(self):
        status, headers, _ = self._app_redirect("/login?next=%2Fapp")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), "/app/login?next=%2Fapp")

    def test_39b_app_subpath_rewrites_same_host_absolute_redirects(self):
        cases = {
            "upstream": ("http://mock-upstream:9000/dashboard?tab=1",
                         "/app/dashboard?tab=1"),
            "request": (f"http://{support.HOST}:{support.PORT}/account", "/app/account"),
        }
        for label, (location, expected) in cases.items():
            with self.subTest(case=label):
                status, headers, _ = self._app_redirect(location)
                self.assertEqual(status, 302)
                self.assertEqual(headers.get("location"), expected)

    def test_39c_app_subpath_leaves_external_redirect(self):
        location = ("https://keycloak.example.com/realms/r/protocol/openid-connect/auth"
                    "?client_id=gw")
        status, headers, _ = self._app_redirect(location)
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), location)

    def test_39d_app_subpath_does_not_double_prefix(self):
        cases = {
            "relative": ("/app/already?x=1", "/app/already?x=1"),
            "absolute": ("http://mock-upstream:9000/app/already?x=1", "/app/already?x=1"),
        }
        for label, (location, expected) in cases.items():
            with self.subTest(case=label):
                status, headers, _ = self._app_redirect(location)
                self.assertEqual(status, 302)
                self.assertEqual(headers.get("location"), expected)

    def test_39e_app_subpath_leaves_relative_without_slash(self):
        status, headers, _ = self._app_redirect("login")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), "login")

    def test_39f_app_subpath_websocket_handshake(self):
        status, headers, ws = support.ws_connect("/appws/socket", auth())
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)
        self.assertEqual(headers.get("x-mock-path"), "/socket")
        self.assertEqual(headers.get("x-mock-forwarded-prefix"), "/appws")

    def test_39g_app_subpath_exact_prefix_redirects_with_trailing_slash(self):
        status, headers, _ = support.http_request("GET", "/app?x=1")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/app/?x=1")

    # --- proxy profiles ----------------------------------------------------

    def test_38_bulk_profile_upstream_http_version(self):
        status, _, body = support.http_request("GET", "/echo/version", auth())
        self.assertEqual(status, 200)
        self.assertEqual(support.json_body(body)["http_version"], "HTTP/1.0")

        status, _, body = support.http_request("GET", "/bulk/version", auth())
        self.assertEqual(status, 200)
        self.assertEqual(support.json_body(body)["http_version"], "HTTP/1.1")

    # --- websocket origin checks -------------------------------------------

    def test_40_cookie_upgrade_foreign_origin(self):
        headers = {"Cookie": "auth_token=" + TOKENS["valid"], "Origin": FOREIGN_ORIGIN}
        status, _, body = support.ws_connect("/ws", headers)
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_41_cookie_upgrade_allowed_origin(self):
        headers = {"Cookie": "auth_token=" + TOKENS["valid"], "Origin": ALLOWED_ORIGIN}
        status, _, ws = support.ws_connect("/ws", headers)
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)

    def test_42_cookie_upgrade_same_origin(self):
        headers = {"Cookie": "auth_token=" + TOKENS["valid"], "Origin": support.BASE}
        status, _, ws = support.ws_connect("/ws", headers)
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)

    def test_43_bearer_upgrade_ignores_origin(self):
        headers = dict(auth(), Origin=FOREIGN_ORIGIN)
        status, _, ws = support.ws_connect("/ws", headers)
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)

    # --- observability -----------------------------------------------------

    def test_60_metrics_is_loopback_only_by_default(self):
        """L4: host-published clients must not read metrics by default."""
        status, _, _ = support.http_request("GET", "/metrics")
        self.assertEqual(status, 403)

    def test_60_metrics_and_auth_failures(self):
        snapshot = self.metrics()
        for key in ("auth_failures", "jwks_refreshes", "active_streams"):
            self.assertIn(key, snapshot)
            self.assertIsInstance(snapshot[key], int)
        before = snapshot["auth_failures"]

        status, _, body = support.http_request("GET", "/echo/metrics-denied")
        self.assertEqual(status, 401)
        self.assertEqual(support.json_body(body)["error"], "unauthorized")

        after = self.metrics()["auth_failures"]
        self.assertGreaterEqual(after, before + 1)

    def test_61_active_streams_counter(self):
        before = self.metrics()["active_streams"]
        status, _, ws = support.ws_connect("/ws", auth())
        self.assertEqual(status, 101)
        try:
            after = self.metrics()["active_streams"]
            self.assertGreaterEqual(after, before + 1)
        finally:
            ws.close()
        self.wait_for_active_streams(before)

    def test_62_access_log_has_identity_and_route(self):
        path = "/echo/log-probe"
        headers = dict(auth())
        headers["Cookie"] = "log_probe_cookie=secret-cookie"
        status, _, _ = support.http_request("GET", path + "?probe=should-not-appear", headers)
        self.assertEqual(status, 200)

        if shutil.which("docker") is None:
            self.skipTest("docker CLI is unavailable")
        container = os.environ.get("GW_CONTAINER", "gw-gateway")
        deadline = time.time() + 10
        entry = raw_line = failure = None
        while time.time() < deadline:
            try:
                completed = subprocess.run(
                    ["docker", "logs", "--tail", "300", container],
                    capture_output=True, text=True, timeout=20,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self.skipTest(f"docker is unavailable: {exc}")
            if completed.returncode != 0:
                message = (completed.stderr or "").strip()
                if "Cannot connect to the Docker daemon" in message or "error during connect" in message:
                    self.skipTest(f"docker is unavailable: {message}")
                failure = message
            else:
                for line in completed.stdout.splitlines():
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if record.get("path") == path:
                        entry, raw_line = record, line
                        break
            if entry:
                break
            time.sleep(0.3)

        if not entry:
            self.fail(f"no access-log entry for {path}: {failure}")
        self.assertEqual(entry.get("route"), "echo")
        self.assertEqual(entry.get("sub"), "alice")
        self.assertEqual(entry.get("status"), 200)
        self.assertEqual(entry.get("method"), "GET")
        self.assertEqual(entry.get("profile"), "default")
        self.assertTrue(entry.get("time"))
        self.assertTrue(entry.get("request_id"))
        self.assertTrue(entry.get("client_ip"))
        self.assertTrue(entry.get("upstream"))
        self.assertIsInstance(entry.get("request_time"), (int, float))
        self.assertIsInstance(entry.get("bytes_sent"), int)
        self.assertNotIn("?", entry.get("path", ""))
        for forbidden in ("cookie", "authorization", "query", "query_string", "args",
                          "request_uri"):
            self.assertNotIn(forbidden, entry)
        self.assertNotIn("secret-cookie", raw_line)
        self.assertNotIn("should-not-appear", raw_line)
        self.assertNotIn(TOKENS["valid"], raw_line)

    # --- per-identity stream cap -------------------------------------------

    def _open_two_streams(self):
        deadline = time.time() + 10
        while time.time() < deadline:
            first = support.ws_connect("/ws", auth())
            if first[0] != 101:
                time.sleep(0.2)
                continue
            second = support.ws_connect("/ws", auth())
            if second[0] == 101:
                return first[2], second[2]
            first[2].close()
            time.sleep(0.2)
        self.fail("could not open two streams (cap not released?)")

    def test_zz_stream_cap(self):
        first, second = self._open_two_streams()
        try:
            status, _, body = support.ws_connect("/ws", auth())
            self.assertEqual(status, 429)
            self.assertEqual(support.json_body(body)["error"], "too_many_requests")
        finally:
            first.close()
            second.close()

        deadline = time.time() + 10
        while time.time() < deadline:
            status, _, ws = support.ws_connect("/ws", auth())
            if status == 101:
                ws.close()
                return
            time.sleep(0.2)
        self.fail("stream slot was not released")


if __name__ == "__main__":
    unittest.main(verbosity=2)
