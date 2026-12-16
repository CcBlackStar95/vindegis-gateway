import asyncio
import socket
import unittest

from vindegis_client import BridgeConfig, HttpService, TunnelServer
from vindegis_client.config import parse_http_services
from vindegis_client.http_proxy import _Request, _join_path, _upstream_headers


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class HttpServiceParsingTests(unittest.TestCase):
    def test_parses_http_services(self):
        services = parse_http_services(
            "elastic=9200=/elastic, app=8081=/app/"
        )
        self.assertEqual(
            services,
            {
                "elastic": HttpService("elastic", 9200, "/elastic"),
                "app": HttpService("app", 8081, "/app"),
            },
        )

    def test_rejects_bad_http_services(self):
        for raw in (
            "elastic",
            "elastic=9200",
            "elastic=/elastic",
            "elastic=9200=relative",
            "elastic=9200=/../secret",
            "elastic=9200=/a?b",
            "elastic=9200=/a=b",
            "elastic=9200=/a,other=9200=/b",
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    parse_http_services(raw)

    def test_config_allows_http_only_and_requires_the_base_url(self):
        config = BridgeConfig(
            gateway_ws_url="wss://gateway.invalid/tunnel",
            services={},
            gateway_http_url="https://gateway.invalid/base/",
            http_services=parse_http_services("elastic=9200=/elastic"),
            allow_no_auth=True,
        )
        self.assertEqual(config.services, {})
        self.assertEqual(config.gateway_http_url, "https://gateway.invalid/base")
        self.assertEqual(config.http_services["elastic"].prefix, "/elastic")

        with self.assertRaisesRegex(ValueError, "GATEWAY_HTTP_URL"):
            BridgeConfig(
                gateway_ws_url="wss://gateway.invalid/tunnel",
                services={},
                http_services=parse_http_services("elastic=9200=/elastic"),
                allow_no_auth=True,
            )

    def test_config_rejects_cross_transport_port_collisions(self):
        with self.assertRaisesRegex(ValueError, "used by both"):
            BridgeConfig(
                gateway_ws_url="wss://gateway.invalid/tunnel",
                services={"mongo": 9200},
                gateway_http_url="https://gateway.invalid/base",
                http_services=parse_http_services("elastic=9200=/elastic"),
                allow_no_auth=True,
            )

    def test_config_requires_https_for_http_services_when_auth_is_enabled(self):
        with self.assertRaisesRegex(ValueError, "GATEWAY_HTTP_URL must use https"):
            BridgeConfig(
                gateway_ws_url="wss://gateway.invalid/tunnel",
                services={},
                gateway_http_url="http://gateway.invalid/base",
                http_services=parse_http_services("elastic=9200=/elastic"),
                token_endpoint="https://keycloak.invalid/token",
                client_id="vindegis-cli",
                username="alice",
                password="secret",
                allow_password_grant=True,
            )

    def test_join_path_preserves_a_trailing_slash(self):
        self.assertEqual(_join_path("/base", "/elastic", "/"), "/base/elastic/")
        self.assertEqual(
            _join_path("/base", "/elastic", "/index"), "/base/elastic/index"
        )

    def test_upstream_headers_replace_authorization_and_host(self):
        request = _Request(
            "GET",
            "/index",
            "HTTP/1.1",
            [
                ("Host", "localhost"),
                ("Authorization", "Bearer local"),
                ("Proxy-Connection", "keep-alive"),
                ("X-Forwarded-For", "203.0.113.10"),
                ("X-Test", "yes"),
            ],
        )
        config = BridgeConfig(
            gateway_ws_url="wss://gateway.invalid/tunnel",
            services={},
            gateway_http_url="https://gateway.invalid/base",
            http_services=parse_http_services("elastic=9200=/elastic"),
            allow_no_auth=True,
        )
        headers = dict(
            _upstream_headers(
                request,
                config,
                config.http_services["elastic"],
                "gateway-token",
                websocket=False,
            )
        )
        self.assertEqual(headers["Host"], "gateway.invalid")
        self.assertEqual(headers["Authorization"], "Bearer gateway-token")
        self.assertEqual(headers["X-Test"], "yes")
        self.assertNotIn("Proxy-Connection", headers)
        self.assertNotIn("X-Forwarded-For", headers)


async def _mock_upstream(reader, writer, captured):
    try:
        head = await reader.readuntil(b"\r\n\r\n")
        captured.append(head)
        lower = head.lower()
        if b"upgrade: websocket" in lower:
            writer.write(
                b"HTTP/1.1 101 Switching Protocols\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n"
                b"Sec-WebSocket-Accept: test-accept\r\n\r\n"
            )
            await writer.drain()
            data = await reader.read(1024)
            writer.write(data)
            await writer.drain()
            return
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip())
        body = await reader.readexactly(length) if length else b""
        captured.append(body)
        payload = (
            f"{head.decode('latin-1')}\nBODY:{body.decode('latin-1', 'replace')}"
        ).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            + f"Content-Length: {len(payload)}\r\n".encode()
            + b"Content-Type: text/plain\r\n"
            + b"Connection: close\r\n\r\n"
            + payload
        )
        await writer.drain()
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


import contextlib  # noqa: E402


class HttpProxyIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.captured = []
        self.upstream_server = await asyncio.start_server(
            lambda r, w: _mock_upstream(r, w, self.captured),
            "127.0.0.1",
            0,
        )
        self.upstream_port = self.upstream_server.sockets[0].getsockname()[1]
        self.local_port = free_port()
        self.config = BridgeConfig(
            gateway_ws_url="wss://gateway.invalid/tunnel",
            services={},
            gateway_http_url=f"http://127.0.0.1:{self.upstream_port}/base",
            http_services={
                "elastic": HttpService("elastic", self.local_port, "/elastic")
            },
            allow_no_auth=True,
        )
        self.server = TunnelServer(self.config)
        await self.server.start()

    async def asyncTearDown(self):
        await self.server.close()
        self.upstream_server.close()
        await self.upstream_server.wait_closed()

    async def _raw_exchange(self, request: bytes) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.local_port)
        try:
            writer.write(request)
            await writer.drain()
            return await reader.read()
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def test_forwards_path_query_and_body(self):
        response = await self._raw_exchange(
            b"POST /index/_search?pretty=true HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Authorization: Bearer local\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: 7\r\n\r\n"
            b'{"q":1}'
        )
        self.assertIn(b"200 OK", response)
        head = self.captured[0].decode("latin-1")
        self.assertIn("POST /base/elastic/index/_search?pretty=true HTTP/1.1", head)
        self.assertNotIn("Authorization: Bearer local", head)
        self.assertIn(f"Host: 127.0.0.1:{self.upstream_port}", head)
        self.assertEqual(self.captured[1], b'{"q":1}')

    async def test_websocket_upgrade_is_relayed_after_101(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.local_port)
        try:
            writer.write(
                b"GET /socket HTTP/1.1\r\n"
                b"Host: localhost\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n"
                b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            await writer.drain()
            head = await reader.readuntil(b"\r\n\r\n")
            self.assertIn(b"101 Switching Protocols", head)
            writer.write(b"ping")
            await writer.drain()
            self.assertEqual(await reader.readexactly(4), b"ping")
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def test_connect_is_refused(self):
        response = await self._raw_exchange(
            b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com\r\n\r\n"
        )
        self.assertIn(b"405 Method Not Allowed", response)


if __name__ == "__main__":
    unittest.main(verbosity=2)
