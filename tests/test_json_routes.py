"""JSON route loading and reload checks (tests/routes.json)."""
import http.client
import json
import os
import subprocess
import time
import unittest
from urllib.parse import urlsplit

JSON_BASE = os.environ.get("GW_JSON_BASE", "")
CONTAINER = os.environ.get("GW_JSON_CONTAINER", "gw-json")
RUNTIME = os.environ.get("GW_JSON_RUNTIME", "")


def request(path, timeout=5):
    parts = urlsplit(JSON_BASE)
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        return response.status, body
    finally:
        conn.close()


def wait_for(path, expected=200, timeout=60):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            status, body = request(path, timeout=2)
            last = (status, body[:200])
            if status == expected:
                return
        except OSError as exc:
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"{path} did not return {expected}: {last}")


def reload_gateway():
    completed = subprocess.run(
        ["docker", "exec", CONTAINER, "openresty", "-s", "reload"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if completed.returncode != 0:
        raise AssertionError(f"reload failed: {completed.stdout}{completed.stderr}")


@unittest.skipUnless(JSON_BASE and RUNTIME, "JSON gateway instance not started")
class JsonRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wait_for("/json/prime")

    def test_01_json_route_is_served(self):
        status, body = request("/json/hello")
        self.assertEqual(status, 200)
        seen = json.loads(body)
        self.assertEqual(seen["path"], "/json/hello")

    def test_02_reload_applies_a_changed_route(self):
        path = os.path.join(RUNTIME, "routes.json")
        with open(path, encoding="utf-8") as handle:
            original = handle.read()
        document = json.loads(original)
        document[0]["prefix"] = "/json-reloaded"
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(document, handle, indent=2)
                handle.write("\n")
            reload_gateway()
            wait_for("/json-reloaded/hello", expected=200)
            wait_for("/json/hello", expected=404)
        finally:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(original)
            reload_gateway()
            wait_for("/json/hello", expected=200)


if __name__ == "__main__":
    unittest.main()
