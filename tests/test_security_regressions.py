"""Security regressions found by the red-team pass.

Normal tests here assert behaviour that already holds. Tests decorated with
``@unittest.expectedFailure`` encode the *desired* behaviour for confirmed gaps;
they are tracked as expected failures so the suite stays green while the gap is
open. When a gap is fixed the test becomes an "unexpected success" and should be
changed to a normal test.

The cases cover issuer/type validation, Host/redirect handling, role parsing,
missing subject claims, and request-parser hardening.
"""
import http.client
import socket
import time
import unittest
from urllib.parse import parse_qs, urlparse

import support

TOKENS = support.load_tokens()
ALLOWED_ORIGIN = "https://app.example.com"
FOREIGN_ORIGIN = "https://evil.example"


def auth(name):
    return {"Authorization": "Bearer " + TOKENS[name]}


class SecurityRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.wait_for_gateway()
        status, _, body = support.http_request("GET", "/echo/prime", auth("valid"))
        if status != 200:
            raise RuntimeError(f"could not prime the gateway: {status} {body[:120]}")

    def raw(self, payload):
        sock = socket.create_connection((support.HOST, support.PORT), timeout=10)
        sock.settimeout(10)
        sock.sendall(payload)
        data = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            pass
        finally:
            sock.close()
        return data

    # --- parser hardening that already holds ------------------------------

    def test_cl_te_is_rejected(self):
        response = self.raw(
            b"POST /echo HTTP/1.1\r\nHost: h\r\nContent-Length: 6\r\n"
            b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n0\r\n\r\n"
        )
        self.assertIn(b" 400 ", response.split(b"\r\n", 1)[0])

    def test_duplicate_content_length_is_rejected(self):
        response = self.raw(
            b"POST /echo HTTP/1.1\r\nHost: h\r\nContent-Length: 6\r\n"
            b"Content-Length: 5\r\nConnection: close\r\n\r\nhello"
        )
        self.assertIn(b" 400 ", response.split(b"\r\n", 1)[0])

    def test_quoted_auth_cookie_is_not_accepted(self):
        status, _, _ = support.http_request(
            "GET", "/echo", {"Cookie": 'auth_token="%s"' % TOKENS["valid"]})
        self.assertEqual(status, 401)

    def test_absolute_form_target_is_normalized(self):
        response = self.raw(
            ("GET http://evil.example/echo HTTP/1.1\r\nHost: %s:%s\r\n"
             "Authorization: Bearer %s\r\nConnection: close\r\n\r\n"
             % (support.HOST, support.PORT, TOKENS["valid"])).encode())
        head, _, body = response.partition(b"\r\n\r\n")
        self.assertIn(b" 200 ", head.split(b"\r\n", 1)[0])
        echoed = support.json_body(body)
        self.assertEqual(echoed["path"], "/echo")
        self.assertNotIn("evil.example", echoed["headers"].get("host", ""))

    def test_backslash_path_traversal_is_rejected(self):
        """L3: Windows/servlet backslash separators must not reach an upstream."""
        for path in ("/echo/..%5c..%5cadmin", "/echo/a%5cb", "/echo/%255c"):
            with self.subTest(path=path):
                status, _, _ = support.http_request("GET", path, auth("valid"))
                self.assertEqual(status, 400)

    def test_client_x_token_exp_is_not_forwarded(self):
        """The gateway owns X-Token-Exp; a client value must be stripped."""
        status, _, body = support.http_request("GET", "/echo", {
            **auth("valid"), "X-Token-Exp": "1",
        })
        self.assertEqual(status, 200)
        self.assertNotIn("x-token-exp", support.json_body(body)["headers"])

    def test_foreign_origin_cookie_upgrade_is_refused(self):
        status, _, _ = support.ws_connect(
            "/ws", {"Cookie": "auth_token=" + TOKENS["valid"], "Origin": FOREIGN_ORIGIN})
        self.assertEqual(status, 403)

    def test_allowed_origin_cookie_upgrade_still_works(self):
        status, _, ws = support.ws_connect(
            "/ws", {"Cookie": "auth_token=" + TOKENS["valid"], "Origin": ALLOWED_ORIGIN})
        try:
            self.assertEqual(status, 101)
        finally:
            if status == 101:
                ws.close()

    # --- confirmed gaps, tracked as expected failures ---------------------

    def test_token_from_foreign_issuer_is_rejected(self):
        """The gateway must validate `iss`, not only the signature."""
        status, _, _ = support.http_request("GET", "/echo", auth("iss_other"))
        self.assertEqual(status, 401)

    def test_token_without_typ_is_rejected(self):
        """A typeless (ID-token style) token must not become a bearer."""
        status, _, _ = support.http_request("GET", "/echo", auth("id_typeless"))
        self.assertEqual(status, 401)

    def test_host_is_not_reflected_in_oidc_redirect_uri(self):
        """An untrusted Host must not be used to build redirect_uri."""
        status, headers, _ = support.http_request("GET", "/login/x", {
            "Host": "evil.example",
            "Sec-Fetch-Mode": "navigate",
            "Accept": "text/html",
        })
        self.assertIn(status, (302, 400))
        if status == 302:
            query = parse_qs(urlparse(headers["location"]).query)
            redirect_uri = query.get("redirect_uri", [""])[0]
            self.assertNotIn("evil.example", redirect_uri)

    def test_role_name_cannot_inject_extra_x_roles(self):
        """A role containing a comma must not create a second role."""
        status, _, _ = support.http_request("GET", "/echo", auth("roles_comma"))
        self.assertEqual(status, 401)

    def test_token_without_sub_is_rejected(self):
        """Low: an authenticated identity must carry a subject."""
        status, _, _ = support.http_request("GET", "/echo", auth("no_sub"))
        self.assertEqual(status, 401)

    def test_cookie_name_is_case_sensitive(self):
        """Low: `Auth_Token` must not be treated as the gateway's cookie."""
        status, _, _ = support.http_request(
            "GET", "/echo", {"Cookie": "Auth_Token=" + TOKENS["valid"]})
        self.assertEqual(status, 401)

    def test_upstream_set_cookie_cannot_overwrite_gateway_cookie(self):
        """New: an upstream must not set `auth_token` for the gateway domain."""
        status, headers, _ = support.http_request("GET", "/echo/set-cookie", {
            **auth("valid"),
            "X-Mock-Set-Cookie": "auth_token=INJECTED; Path=/; HttpOnly",
        })
        self.assertEqual(status, 200)
        self.assertNotIn("auth_token=", headers.get("set-cookie", ""))

    def test_upstream_x_accel_redirect_is_not_followed(self):
        """New: an upstream must not trigger an nginx internal redirect."""
        status, _, body = support.http_request("GET", "/echo/accel", {
            **auth("valid"),
            "X-Mock-Accel-Redirect": "/metrics",
        })
        self.assertEqual(status, 200)
        self.assertIn(b'"path"', body)

    PRESIGNED = ("X-Amz-Algorithm=AWS4-HMAC-SHA256"
                 "&X-Amz-Credential=test-access%2Fscope"
                 "&X-Amz-Date=20260101T000000Z"
                 "&X-Amz-SignedHeaders=host"
                 "&X-Amz-Signature=deadbeef")

    def test_presigned_url_bypasses_gateway_auth_on_enabled_route(self):
        status, _, body = support.http_request(
            "GET", "/presigned-store/file?" + self.PRESIGNED)
        self.assertEqual(status, 200)
        echoed = support.json_body(body)
        self.assertTrue(echoed["path"].startswith("/testbucket/file"))
        self.assertNotIn("authorization", echoed["headers"])
        self.assertNotIn("x-amz-date", echoed["headers"])

    def test_s3_routes_do_not_forward_gateway_credentials(self):
        """L1: verify first, then strip the bearer/identity headers before S3."""
        cases = (
            ("bearer", auth("valid")),
            ("cookie", {"Cookie": "auth_token=" + TOKENS["valid"]}),
        )
        for label, headers in cases:
            with self.subTest(label=label):
                status, _, body = support.http_request("GET", "/store/key", headers)
                self.assertEqual(status, 200)
                seen = support.json_body(body)["headers"]
                self.assertNotIn("authorization", seen)
                self.assertNotIn("x-user", seen)
                self.assertNotIn("x-email", seen)
                self.assertNotIn("x-roles", seen)

    def test_presigned_route_strips_client_authorization(self):
        """L2: a presigned capability must not forward a client Authorization."""
        status, _, body = support.http_request(
            "GET", "/presigned-store/file?" + self.PRESIGNED,
            {"Authorization": "Bearer " + TOKENS["valid"]},
        )
        self.assertEqual(status, 200)
        self.assertNotIn("authorization", support.json_body(body)["headers"])

    def test_presigned_url_cannot_add_an_unsigned_amz_header(self):
        status, _, body = support.http_request(
            "GET", "/presigned-store/file?" + self.PRESIGNED,
            {"X-Amz-Copy-Source": "/testbucket/hello.txt"})
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"],
                         "unsigned_presigned_header")

    def test_presigned_route_requires_auth_without_a_signature(self):
        status, _, _ = support.http_request("GET", "/presigned-store/file")
        self.assertEqual(status, 401)

    def test_incomplete_presigned_query_does_not_bypass_auth(self):
        status, _, _ = support.http_request(
            "GET", "/presigned-store/file?X-Amz-Signature=")
        self.assertEqual(status, 401)

    def test_presigned_s3_query_is_rejected_explicitly(self):
        status, _, body = support.http_request(
            "GET",
            "/store-signed/key?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=dead",
            auth("valid"),
        )
        self.assertEqual(status, 400)
        self.assertEqual(support.json_body(body)["error"], "presigned_unsupported")

    def test_virtual_hosted_s3_moves_bucket_into_host(self):
        status, _, body = support.http_request("GET", "/vstore/file", auth("valid"))
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"], "/file")
        self.assertEqual(seen["headers"]["host"], "testbucket.mock-upstream:9000")

    def test_chunked_body_is_not_split_into_a_second_request(self):
        """The upstream must see one request, not an embedded one."""
        smuggled = b"GET /smuggled HTTP/1.1\r\nHost: mock-upstream\r\n\r\n"
        chunked = (f"{len(smuggled):x}\r\n".encode() + smuggled
                   + b"\r\n0\r\nX-Raw-Trailer: yes\r\n\r\n")
        for route in ("/raw-default", "/raw-bulk"):
            request = (
                f"POST {route} HTTP/1.1\r\n"
                f"Host: {support.HOST}:{support.PORT}\r\n"
                f"Authorization: Bearer {TOKENS['valid']}\r\n"
                "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            ).encode() + chunked
            sock = socket.create_connection((support.HOST, support.PORT), timeout=10)
            try:
                sock.sendall(request)
                response = http.client.HTTPResponse(sock)
                response.begin()
                body = response.read()
                status = response.status
            finally:
                sock.close()
            self.assertEqual(status, 200, body[:300])
            seen = support.json_body(body)
            self.assertEqual(seen["body_len"], len(smuggled), (route, seen))
            self.assertEqual(seen["extra_len"], 0, (route, seen))
            self.assertFalse(seen["ambiguous"], (route, seen))
            self.assertEqual(seen["body_prefix"],
                             smuggled[:24].decode("latin1"), (route, seen))

    def test_slowloris_partial_headers_time_out(self):
        """Live check: partial headers are dropped near client_header_timeout."""
        sock = socket.create_connection((support.HOST, support.PORT), timeout=5)
        try:
            sock.settimeout(15)
            sock.sendall(b"GET /healthz HTTP/1.1\r\nHost: h\r\n")
            started = time.monotonic()
            response = sock.recv(2048)
            elapsed = time.monotonic() - started
        finally:
            sock.close()
        self.assertLess(elapsed, 14)
        if response:
            self.assertIn(b" 408 ", response.split(b"\r\n", 1)[0])

    def test_login_logout_clears_session_and_redirects_to_idp(self):
        status, headers, _ = support.http_request("GET", "/login/logout")
        self.assertEqual(status, 302)
        self.assertTrue(headers.get("location", "").startswith(
            "http://mock-oidc:8080/logout"))

    def test_signed_s3_oversized_content_length_is_rejected_early(self):
        """Do not buffer a declared >16 MiB signed S3 body first."""
        response = self.raw(
            ("PUT /store-signed/big HTTP/1.1\r\nHost: %s:%s\r\n"
             "Authorization: Bearer %s\r\nContent-Length: %d\r\n"
             "Connection: close\r\n\r\n"
             % (support.HOST, support.PORT, TOKENS["valid"],
                16 * 1024 * 1024 + 1)).encode())
        self.assertIn(b" 413 ", response.split(b"\r\n", 1)[0])
        self.assertIn(b"multipart", response)
        self.assertIn(b"presigned", response)

    def test_cookie_request_without_origin_is_refused(self):
        """Fail closed for cookie-auth state changes without Origin."""
        status, _, body = support.http_request("POST", "/echo", {
            "Cookie": "auth_token=" + TOKENS["valid"],
        })
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_cookie_request_with_same_origin_is_allowed(self):
        status, _, _ = support.http_request("POST", "/echo", {
            "Cookie": "auth_token=" + TOKENS["valid"],
            "Origin": support.BASE,
        })
        self.assertEqual(status, 200)

    def test_cookie_request_with_foreign_origin_is_refused(self):
        status, _, _ = support.http_request("POST", "/echo", {
            "Cookie": "auth_token=" + TOKENS["valid"],
            "Origin": FOREIGN_ORIGIN,
        })
        self.assertEqual(status, 403)

    def test_tunnel_secret_is_not_shared_with_app_upstreams(self):
        """The tunnel assertion must differ from the app upstream one."""
        status, _, body = support.http_request("GET", "/echo/secret", auth("valid"))
        self.assertEqual(status, 200)
        seen = support.json_body(body)["headers"]
        self.assertEqual(seen.get("x-gateway-secret"), "test-upstream-secret")

        status, headers, ws = support.ws_connect("/tunnel/mongo", auth("valid"))
        try:
            self.assertEqual(status, 101)
            self.assertEqual(headers.get("x-mock-gateway-secret"), "test-tunnel-secret")
        finally:
            if status == 101:
                ws.close()

    def test_http_method_override_is_not_forwarded(self):
        """New: a method-override header must not reach an upstream."""
        status, _, body = support.http_request("GET", "/echo/override", {
            **auth("valid"),
            "X-HTTP-Method-Override": "DELETE",
        })
        self.assertEqual(status, 200)
        echoed = support.json_body(body)
        self.assertNotIn("x-http-method-override", echoed["headers"])

    def test_http_method_override_is_stripped_on_write_roles_route(self):
        """New: the override must be stripped before the read/write check."""
        status, _, body = support.http_request("GET", "/rw/override", {
            **auth("valid"),
            "X-HTTP-Method-Override": "DELETE",
        })
        self.assertEqual(status, 200)
        echoed = support.json_body(body)["headers"]
        self.assertNotIn("x-http-method-override", echoed)

    def test_original_url_headers_are_not_forwarded(self):
        """New: routing overrides must not reach an upstream that trusts them."""
        status, _, body = support.http_request("GET", "/echo/url", {
            **auth("valid"),
            "X-Original-URL": "/admin",
            "X-Rewrite-URL": "/admin",
        })
        self.assertEqual(status, 200)
        echoed = support.json_body(body)["headers"]
        self.assertNotIn("x-original-url", echoed)
        self.assertNotIn("x-rewrite-url", echoed)


    def test_presigned_passthrough_keeps_public_path_and_host(self):
        status, _, body = support.http_request(
            "GET", "/presigned-data/testbucket/file?" + self.PRESIGNED)
        self.assertEqual(status, 200)
        seen = support.json_body(body)
        self.assertEqual(seen["path"].split("?", 1)[0], "/testbucket/file")
        self.assertEqual(seen["headers"]["host"],
                         f"{support.HOST}:{support.PORT}")

    def test_presigned_passthrough_preserves_percent_encoding(self):
        status, _, body = support.http_request(
            "GET", "/presigned-data/testbucket/a%40b%20c.txt?" + self.PRESIGNED)
        self.assertEqual(status, 200)
        self.assertEqual(
            support.json_body(body)["path"].split("?", 1)[0],
            "/testbucket/a%40b%20c.txt",
        )

    def test_presigned_unsigned_checksum_header_is_stripped(self):
        status, _, body = support.http_request(
            "GET", "/presigned-data/testbucket/file?" + self.PRESIGNED,
            {"X-Amz-Checksum-Crc32": "AAAAAA=="})
        self.assertEqual(status, 200)
        self.assertNotIn("x-amz-checksum-crc32",
                         support.json_body(body)["headers"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
