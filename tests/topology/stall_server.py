#!/usr/bin/env python3
"""TCP target that accepts connections and never reads or writes.

Used to hold both directions of a tunnel relay open so the MAX_AGE expiry path
can be tested without a real, unresponsive database.
"""
import socket
import threading
import time

PORT = 9000


def handle(conn):
    # Deliberately do not read or write; keep the socket open.
    time.sleep(3600)


def main():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("0.0.0.0", PORT))
    listener.listen(64)
    print("stall server on", PORT, flush=True)
    while True:
        conn, _ = listener.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
