"""Local/private topology matrix.

Exercises the modes that are not covered by the main gateway suite:

* gateway-only: raw TCP must be refused (no tunnel route);
* gateway + tunnel: a generic WebSocket client reaches a raw TCP echo service;
* gateway + tunnel + client: an unmodified TCP client reaches the same service
  through the local client listener;
* negative cases: tunnel without the gateway secret, unknown tunnel service,
  base tunnel role without the per-service role, and a token for another service.

The runner (run.ps1/run.sh) starts the containers and sets these variables.
"""
import os
import socket
import sys
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import support  # noqa: E402

TOKENS = support.load_tokens()
GATEWAY = urlsplit(os.environ.get("GW_TOPOLOGY_BASE", "http://127.0.0.1:18080"))
TUNNEL = urlsplit(os.environ.get("GW_TOPOLOGY_TUNNEL", "http://127.0.0.1:18090"))
GATEWAY_ONLY = urlsplit(
    os.environ.get("GW_TOPOLOGY_GATEWAY_ONLY", "http://127.0.0.1:18082")
)
CLIENT = urlsplit(os.environ.get("GW_TOPOLOGY_CLIENT", "http://127.0.0.1:18091"))
STALL_TUNNEL = urlsplit(
    os.environ.get("GW_TOPOLOGY_STALL_TUNNEL", "http://127.0.0.1:18095")
)
SECRET = os.environ.get("GW_TOPOLOGY_SECRET", "topology-secret")


def auth(token="valid"):
    return {"Authorization": "Bearer " + TOKENS[token]}


def http_status(base, path, headers=None, timeout=5):
    import http.client

    conn = http.client.HTTPConnection(base.hostname, base.port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def wait_for_http(base, path="/healthz", timeout=60):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            if http_status(base, path, timeout=2) == 200:
                return
        except OSError as exc:
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"{base.geturl()} did not become healthy: {last}")


def wait_for_tcp(host, port, timeout=60):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            sock = socket.create_connection((host, port), timeout=2)
            sock.close()
            return
        except OSError as exc:
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"tcp {host}:{port} did not open: {last}")


def ws(path, headers=None):
    return support.ws_connect(
        path, headers, host=GATEWAY.hostname, port=GATEWAY.port
    )


class TopologyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wait_for_http(GATEWAY)
        wait_for_http(GATEWAY_ONLY)
        wait_for_http(TUNNEL)
        wait_for_http(STALL_TUNNEL)
        wait_for_tcp(CLIENT.hostname, CLIENT.port)

    def test_01_gateway_only_refuses_raw_tcp(self):
        # No tunnel route is configured in gateway-only mode.
        status = http_status(GATEWAY_ONLY, "/tunnel/mongo", auth())
        self.assertEqual(status, 404)

    def test_02_tunnel_requires_the_gateway_secret(self):
        status, _, _ = support.ws_connect(
            "/tunnel/mongo", host=TUNNEL.hostname, port=TUNNEL.port
        )
        self.assertEqual(status, 403)

    def test_03_tunnel_rejects_unknown_service_with_the_secret(self):
        status, _, _ = support.ws_connect(
            "/tunnel/unknown",
            {"X-Gateway-Secret": SECRET},
            host=TUNNEL.hostname,
            port=TUNNEL.port,
        )
        self.assertEqual(status, 404)

    def test_04_generic_websocket_client_echoes_through_the_tunnel(self):
        status, _, ws_obj = ws("/tunnel/mongo", auth())
        self.assertEqual(status, 101)
        self.addCleanup(ws_obj.close)
        ws_obj.send_binary(b"topology")
        ws_obj.expect(0x2, b"topology")

    def test_05_token_for_another_service_is_forbidden(self):
        status, _, body = ws("/tunnel/mongo", auth("service_redis"))
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_06_base_tunnel_role_alone_is_forbidden(self):
        status, _, body = ws("/tunnel/mongo", auth("tunnel_only"))
        self.assertEqual(status, 403)
        self.assertEqual(support.json_body(body)["error"], "forbidden")

    def test_07_missing_service_segment_is_refused(self):
        status, _, body = ws("/tunnel", auth())
        self.assertEqual(status, 400)
        self.assertEqual(support.json_body(body)["error"], "bad_request")

    def test_08_local_client_tcp_echo(self):
        # Unmodified TCP client -> client bridge -> gateway -> tunnel -> echo.
        # Docker publishes the host port before the bridge logs "listening", so
        # retry briefly instead of treating that startup race as a failure.
        payload = b"client-topology"
        deadline = time.time() + 30
        last = b""
        while time.time() < deadline:
            try:
                sock = socket.create_connection(
                    (CLIENT.hostname, CLIENT.port), timeout=15
                )
            except OSError:
                time.sleep(0.5)
                continue
            try:
                sock.sendall(payload)
                received = b""
                read_deadline = time.time() + 5
                while len(received) < len(payload) and time.time() < read_deadline:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    received += chunk
                last = received
                if received == payload:
                    return
            except OSError as exc:
                # The Docker-published host port can accept before the bridge
                # binds, and a reset is the same startup race as a refusal.
                last = repr(exc)
            finally:
                sock.close()
            time.sleep(0.5)
        self.assertEqual(last, payload, "client bridge did not echo the payload")

    @staticmethod
    def _close(ws):
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass

    def test_09_max_age_releases_a_stalled_relay(self):
        """M: a relay stalled on both TCP directions must release its slot at
        MAX_AGE. The stall tunnel runs with MAX_AGE=2 and MAX_PER_IDENTITY=1."""
        headers = {"X-Gateway-Secret": SECRET, "X-User": "stall-leak"}
        status, _, held = support.ws_connect(
            "/tunnel/stall", headers,
            host=STALL_TUNNEL.hostname, port=STALL_TUNNEL.port)
        self.assertEqual(status, 101)
        if status != 101:
            return
        self.addCleanup(self._close, held)
        held.send_binary(b"x" * (8 << 20))
        time.sleep(14)  # MAX_AGE=2 + the websockets close timeout
        status, _, released = support.ws_connect(
            "/tunnel/stall", headers,
            host=STALL_TUNNEL.hostname, port=STALL_TUNNEL.port)
        self.addCleanup(self._close, released)
        self.assertEqual(status, 101)
        status, _, other = support.ws_connect(
            "/tunnel/stall", {"X-Gateway-Secret": SECRET, "X-User": "other"},
            host=STALL_TUNNEL.hostname, port=STALL_TUNNEL.port)
        self.addCleanup(self._close, other)
        self.assertEqual(status, 101)


if __name__ == "__main__":
    unittest.main(verbosity=2)
