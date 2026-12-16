"""Idle stream timeout and per-identity stream-slot release.

Runs against the dedicated gateway started by tests/run.ps1 / tests/run.sh
with STREAM_IDLE_TIMEOUT=2s and STREAM_MAX_PER_IDENTITY=1. Skipped unless
GW_IDLE_BASE is set.
"""
import http.client
import os
import socket
import time
import unittest
from urllib.parse import urlsplit

import support

IDLE_BASE = os.environ.get("GW_IDLE_BASE")
TIMEOUT_SECONDS = float(os.environ.get("GW_IDLE_TIMEOUT_SECONDS", "2"))


@unittest.skipUnless(IDLE_BASE, "GW_IDLE_BASE not set (idle-timeout gateway not started)")
class IdleTimeoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parts = urlsplit(IDLE_BASE)
        cls.host = parts.hostname or "127.0.0.1"
        cls.port = parts.port or 80
        cls.auth = {"Authorization": "Bearer " + support.load_tokens()["valid"]}
        deadline = time.time() + 90
        last = None
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection(cls.host, cls.port, timeout=2)
                try:
                    conn.request("GET", "/healthz")
                    response = conn.getresponse()
                    body = response.read()
                finally:
                    conn.close()
                if response.status == 200 and body.strip() == b"ok":
                    return
                last = (response.status, body[:200])
            except OSError as exc:
                last = exc
            time.sleep(0.5)
        raise RuntimeError(f"idle-timeout gateway did not become healthy: {last}")

    def _connect(self):
        return support.ws_connect("/ws", self.auth, timeout=10,
                                  host=self.host, port=self.port)

    def test_idle_timeout_closes_stream_and_releases_slot(self):
        status, _, ws = self._connect()
        self.assertEqual(status, 101)
        self.addCleanup(ws.close)

        # Alive before the idle limit.
        ws.send_binary(b"a")
        ws.expect(0x2, b"a")

        # Still alive below the timeout (0.8s < 2s).
        time.sleep(0.8)
        self.assertLess(0.8, TIMEOUT_SECONDS)
        ws.send_binary(b"b")
        ws.expect(0x2, b"b")

        # Past the idle limit the gateway must close the connection: recv_frame
        # has to see EOF/reset (ConnectionError), not wait for its own timeout.
        time.sleep(TIMEOUT_SECONDS + 1.5)
        ws.sock.settimeout(10)
        try:
            frame = ws.recv_frame()
        except ConnectionError:
            pass
        except socket.timeout:
            self.fail("idle stream stayed open: recv timed out instead of EOF")
        else:
            self.fail(f"idle stream was not closed (got frame {frame!r})")

        # The stream slot (STREAM_MAX_PER_IDENTITY=1) must be released once
        # nginx finishes the closed request and runs the log phase.
        deadline = time.time() + 5
        last = None
        while time.time() < deadline:
            status, _, fresh = self._connect()
            if status == 101:
                fresh.close()
                return
            last = (status, fresh)
            time.sleep(0.2)
        self.fail(f"stream slot was not released after idle timeout (last {last!r})")


if __name__ == "__main__":
    unittest.main(verbosity=2)
