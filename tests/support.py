"""HTTP and WebSocket client helpers for the gateway tests (stdlib only)."""
import base64
import hashlib
import http.client
import json
import os
import pathlib
import socket
import struct
import time
from urllib.parse import urlsplit

BASE = os.environ.get("GW_BASE", "http://127.0.0.1:8080")
_parts = urlsplit(BASE)
HOST = _parts.hostname or "127.0.0.1"
PORT = _parts.port or (443 if _parts.scheme == "https" else 80)
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def load_tokens():
    return json.loads((FIXTURES / "tokens.json").read_text(encoding="utf-8"))


def json_body(body):
    return json.loads(body.decode("utf-8"))


def http_request(method, path, headers=None, body=None, timeout=10):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


def wait_for_gateway(timeout=90):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            status, _, body = http_request("GET", "/healthz", timeout=2)
            if status == 200 and body.strip() == b"ok":
                return
        except OSError as exc:
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"gateway did not become healthy: {last}")


class WebSocket:
    def __init__(self, sock, leftover=b""):
        self.sock = sock
        self.buffer = bytearray(leftover)

    def _read_exact(self, n):
        while len(self.buffer) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("connection closed")
            self.buffer += chunk
        data = bytes(self.buffer[:n])
        del self.buffer[:n]
        return data

    def send_frame(self, opcode, payload):
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        size = len(payload)
        header = bytes([0x80 | opcode])
        if size < 126:
            header += bytes([0x80 | size])
        elif size < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", size)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", size)
        self.sock.sendall(header + mask + masked)

    def send_text(self, text):
        self.send_frame(0x1, text.encode("utf-8"))

    def send_binary(self, data):
        self.send_frame(0x2, data)

    def recv_frame(self):
        b1, b2 = self._read_exact(2)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        size = b2 & 0x7F
        if size == 126:
            size = struct.unpack("!H", self._read_exact(2))[0]
        elif size == 127:
            size = struct.unpack("!Q", self._read_exact(8))[0]
        mask = self._read_exact(4) if masked else None
        payload = self._read_exact(size)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return opcode, payload

    def expect(self, opcode, payload, timeout=5):
        self.sock.settimeout(timeout)
        got_opcode, got_payload = self.recv_frame()
        if (got_opcode, got_payload) != (opcode, payload):
            raise AssertionError(f"expected opcode {opcode} payload {payload!r}, "
                                 f"got opcode {got_opcode} payload {got_payload!r}")

    def close(self):
        try:
            self.send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _read_chunked(sock, buffer):
    buffer = bytearray(buffer)
    body = bytearray()

    def fill():
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("connection closed in chunked body")
        buffer.extend(chunk)

    while True:
        while b"\r\n" not in buffer:
            fill()
        line_end = buffer.index(b"\r\n")
        size = int(bytes(buffer[:line_end]).split(b";")[0], 16)
        del buffer[:line_end + 2]
        if size == 0:
            return bytes(body)
        while len(buffer) < size + 2:
            fill()
        body.extend(buffer[:size])
        del buffer[:size + 2]


def _read_error_body(sock, headers, buffer):
    encoding = headers.get("transfer-encoding", "").lower()
    length = headers.get("content-length")
    if "chunked" in encoding:
        return _read_chunked(sock, buffer)
    if length is not None:
        body = bytearray(buffer)
        while len(body) < int(length):
            chunk = sock.recv(4096)
            if not chunk:
                break
            body.extend(chunk)
        return bytes(body[:int(length)])
    body = bytearray(buffer)
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return bytes(body)
        body.extend(chunk)


def ws_connect(path, headers=None, timeout=10, host=None, port=None):
    """Open a WebSocket handshake.

    Returns (101, response_headers, WebSocket) or (status, headers, body_bytes).
    `host`/`port` override the default GW_BASE target (used by the topology
    matrix for the tunnel and client instances).
    """
    host = host or HOST
    port = port or PORT
    sock = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [
        f"GET {path} HTTP/1.1",
        f"Host: {host}:{port}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {key}",
        "Sec-WebSocket-Version: 13",
    ]
    for name, value in (headers or {}).items():
        lines.append(f"{name}: {value}")
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))

    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            sock.close()
            raise ConnectionError("connection closed during handshake")
        data += chunk
    raw_head, _, leftover = data.partition(b"\r\n\r\n")
    lines = raw_head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    response_headers = {}
    for line in lines[1:]:
        if ":" in line:
            name, value = line.split(":", 1)
            response_headers[name.strip().lower()] = value.strip()

    if status != 101:
        sock.settimeout(5)
        body = _read_error_body(sock, response_headers, leftover)
        sock.close()
        return status, response_headers, body

    expected = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    if response_headers.get("sec-websocket-accept") != expected:
        sock.close()
        raise AssertionError("bad Sec-WebSocket-Accept")
    return 101, response_headers, WebSocket(sock, leftover)
