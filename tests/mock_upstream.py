#!/usr/bin/env python3
"""Mock upstream for the gateway tests: HTTP echo plus a WebSocket echo.

Runs on PORT (default 9000). The HTTP response is JSON with method, path,
headers and body, so tests can assert what the gateway forwarded (path mapping,
identity headers, cookie stripping). A request with `Upgrade: websocket` gets a
101 handshake and every text/binary frame is echoed back unchanged.
"""
import base64
import hashlib
import json
import os
import socket
import socketserver
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connection closed")
        buf += chunk
    return buf


def recv_frame(sock):
    b1, b2 = read_exact(sock, 2)
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read_exact(sock, 8))[0]
    mask = read_exact(sock, 4) if masked else None
    payload = read_exact(sock, length)
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def send_frame(sock, opcode, payload, fin=True):
    header = bytes([(0x80 if fin else 0x00) | opcode])
    size = len(payload)
    if size < 126:
        header += bytes([size])
    elif size < 65536:
        header += bytes([126]) + struct.pack("!H", size)
    else:
        header += bytes([127]) + struct.pack("!Q", size)
    sock.sendall(header + payload)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "mock-upstream"

    def log_message(self, *args):
        pass

    def _echo_http(self):
        location = self.headers.get("X-Mock-Redirect")
        if location is not None:
            status = int(self.headers.get("X-Mock-Redirect-Status") or "302")
            self.send_response(status)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        payload = {
            "method": self.command,
            "path": self.path,
            "http_version": self.request_version,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body.decode("utf-8", "replace"),
            "client": self.client_address[0],
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        cookie = self.headers.get("X-Mock-Set-Cookie")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        accel = self.headers.get("X-Mock-Accel-Redirect")
        if accel:
            self.send_header("X-Accel-Redirect", accel)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _websocket(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        # expose what the gateway forwarded, for the app_subpath checks
        self.send_header("X-Mock-Path", self.path)
        self.send_header("X-Mock-Forwarded-Prefix",
                         self.headers.get("X-Forwarded-Prefix", ""))
        self.send_header("X-Mock-Gateway-Secret",
                         self.headers.get("X-Gateway-Secret", ""))
        self.send_header("X-Mock-Upgrade", self.headers.get("Upgrade", ""))
        self.send_header("X-Mock-Connection", self.headers.get("Connection", ""))
        self.end_headers()
        self.wfile.flush()
        sock = self.connection
        try:
            while True:
                fin, opcode, payload = recv_frame(sock)
                if opcode == 0x8:
                    send_frame(sock, 0x8, payload)
                    break
                if opcode == 0x9:
                    send_frame(sock, 0xA, payload)
                    continue
                if opcode in (0x1, 0x2):
                    send_frame(sock, opcode, payload, fin)
        except (ConnectionError, OSError):
            pass
        finally:
            self.close_connection = True

    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self._websocket()
        else:
            self._echo_http()

    do_POST = _echo_http
    do_PUT = _echo_http
    do_PATCH = _echo_http
    do_DELETE = _echo_http
    do_HEAD = _echo_http


class RawHandler(socketserver.StreamRequestHandler):
    """Strict one-request parser used to detect outbound desync.

    It reads exactly one request using its declared framing and reports any
    bytes left on the connection, plus whether both CL and TE were present.
    A correct gateway forwards one request and no leftover request line.
    """

    def handle(self):
        try:
            self.connection.settimeout(5)
            request_line = self.rfile.readline(8192)
            if not request_line:
                return
            method, path, _ = request_line.decode("latin1").strip().split(" ", 2)
            headers = {}
            while True:
                line = self.rfile.readline(8192)
                if not line or line in (b"\r\n", b"\n"):
                    break
                name, value = line.decode("latin1").split(":", 1)
                headers[name.lower().strip()] = value.strip()

            transfer_encoding = headers.get("transfer-encoding", "").lower()
            content_length = headers.get("content-length")
            ambiguous = bool(transfer_encoding and content_length)
            body = b""
            if transfer_encoding == "chunked":
                while True:
                    size_line = self.rfile.readline(1024)
                    size = int(size_line.split(b";", 1)[0].strip(), 16)
                    if size == 0:
                        while True:
                            trailer = self.rfile.readline(1024)
                            if not trailer or trailer in (b"\r\n", b"\n"):
                                break
                        break
                    body += self.rfile.read(size)
                    self.rfile.read(2)
            elif content_length:
                body = self.rfile.read(int(content_length)) if int(content_length) else b""

            extra = b""
            self.connection.settimeout(0.2)
            try:
                extra = self.connection.recv(4096)
            except (socket.timeout, OSError):
                pass

            payload = json.dumps({
                "method": method,
                "path": path,
                "body_len": len(body),
                "transfer_encoding": transfer_encoding,
                "content_length": content_length,
                "ambiguous": ambiguous,
                "extra_len": len(extra),
                "extra_prefix": extra[:24].decode("latin1"),
                "body_prefix": body[:24].decode("latin1"),
            }).encode()
            self.wfile.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + b"Content-Length: " + str(len(payload)).encode()
                + b"\r\nConnection: close\r\n\r\n" + payload
            )
            self.wfile.flush()
        except (ValueError, ConnectionError, OSError):
            try:
                self.wfile.write(
                    b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n"
                    b"Connection: close\r\n\r\n"
                )
            except OSError:
                pass


class RawServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    port = int(os.environ.get("PORT", "9000"))
    raw_port = int(os.environ.get("RAW_PORT", "9001"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.daemon_threads = True
    raw = RawServer(("0.0.0.0", raw_port), RawHandler)
    threading.Thread(target=raw.serve_forever, daemon=True).start()
    print("mock upstream listening on", port, "raw on", raw_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
