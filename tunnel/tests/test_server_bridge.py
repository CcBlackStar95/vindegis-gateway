"""Security regressions for the tunnel target/host validation.

Run from the repository root:

    python -m unittest discover -s tunnel/tests -v

Covers alias/IP/metadata rejection, resolution checks and DNS pinning at
connect time.
"""
import asyncio
import json
import os
import pathlib
import sys
import ipaddress
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["GATEWAY_TUNNEL_SECRET"] = "unit-test-secret-0123456789"
os.environ["GATEWAY_TUNNEL_SECRET_PREVIOUS"] = "unit-test-previous-0123456789"
os.environ.setdefault("TUNNEL_SERVICES", "mongo=mongodb:27017")

import server_bridge  # noqa: E402


class TargetValidationTest(unittest.TestCase):
    def test_accepts_service_dns_names(self):
        for host in ("mongodb", "mongo.default.svc.cluster.local", "redis"):
            self.assertEqual(server_bridge.validate_target_host(host), host)

    def test_rejects_local_aliases(self):
        with mock.patch.object(server_bridge, "ALLOW_HOST_TARGETS", False):
            for host in ("localhost", "localhost.", "foo.localhost",
                         "host.docker.internal", "gateway.docker.internal"):
                with self.assertRaises(ValueError):
                    server_bridge.validate_target_host(host)

    def test_host_aliases_allowed_only_when_enabled(self):
        with mock.patch.object(server_bridge, "ALLOW_HOST_TARGETS", True):
            self.assertEqual(
                server_bridge.validate_target_host("host.docker.internal"),
                "host.docker.internal",
            )
            self.assertEqual(
                server_bridge.validate_target_host("HOST.DOCKER.INTERNAL."),
                "HOST.DOCKER.INTERNAL.",
            )
            for host in ("localhost", "foo.localhost", "127.0.0.1",
                         "metadata.google.internal"):
                with self.assertRaises(ValueError):
                    server_bridge.validate_target_host(host)

    def test_rejects_ip_literals(self):
        for host in ("127.0.0.1", "0.0.0.0", "::1", "[::1]", "10.0.0.5"):
            with self.assertRaises(ValueError):
                server_bridge.validate_target_host(host)

    def test_parse_map_accepts_a_valid_map(self):
        services = server_bridge.parse_map(json.dumps({
            "version": 1,
            "services": {"mongo": {"host": "mongodb", "port": 27017}},
        }))
        self.assertEqual(services, {"mongo": ("mongodb", 27017)})

    def test_parse_map_rejects_ip_targets_and_bad_ports(self):
        for target in ({"host": "127.0.0.1", "port": 27017},
                       {"host": "mongodb", "port": 0},
                       {"host": "mongodb", "port": 70000},
                       {"host": "mongodb", "port": True}):
            with self.assertRaises(ValueError):
                server_bridge.parse_map(json.dumps({
                    "version": 1,
                    "services": {"mongo": target},
                }))

    def test_service_for_extracts_only_the_first_segment(self):
        self.assertEqual(server_bridge.service_for("/tunnel/mongo"), "mongo")
        self.assertEqual(server_bridge.service_for("/tunnel/mongo/x"), "mongo")
        self.assertEqual(server_bridge.service_for("/tunnel/mongo?x=1"), "mongo")
        self.assertIsNone(server_bridge.service_for("/tunnel/"))
        self.assertIsNone(server_bridge.service_for("/other/mongo"))

    # --- confirmed gap: string validation is not resolution validation ---

    def test_metadata_service_name_is_rejected(self):
        """Cloud metadata names must not pass the target allowlist."""
        with self.assertRaises(ValueError):
            server_bridge.validate_target_host("metadata.google.internal")

    def test_loopback_dns_name_is_rejected(self):
        """A DNS name resolving to loopback must be rejected."""
        with self.assertRaises(ValueError):
            server_bridge.validate_target_host("127.0.0.1.nip.io")

    def test_rejects_numeric_and_encoded_ip_literals(self):
        for host in (
            "1684301000",
            "0x646464c8",
            "0X7F000001",
            "host。docker。internal",
            "host.docker.internal\x00.evil",
        ):
            with self.assertRaises(ValueError):
                server_bridge.validate_target_host(host)

    def test_cgnat_metadata_range_is_forbidden(self):
        self.assertTrue(
            server_bridge._forbidden_address(ipaddress.ip_address("100.100.100.200"))
        )
        self.assertTrue(
            server_bridge._forbidden_address(ipaddress.ip_address("100.64.0.1"))
        )
        self.assertFalse(
            server_bridge._forbidden_address(ipaddress.ip_address("172.17.0.1"))
        )

    def test_private_dns_name_is_rejected(self):
        """A DNS name resolving to a private address must be rejected."""
        with self.assertRaises(ValueError):
            server_bridge.validate_target_host("192.168.1.10.nip.io")

    def test_open_target_refuses_loopback(self):
        with self.assertRaises(OSError):
            asyncio.run(server_bridge.open_target("localhost", 9))

    def test_map_signature_detects_same_size_content_change(self):
        """Reload detection must hash content, not only mtime and size."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "services.json"
            first = b'{"version":1,"services":{"mongo":{"host":"aaa","port":27017}}}'
            second = b'{"version":1,"services":{"mongo":{"host":"bbb","port":27017}}}'
            self.assertEqual(len(first), len(second))
            path.write_bytes(first)
            stat = path.stat()
            before = server_bridge.map_signature(path)
            path.write_bytes(second)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            after = server_bridge.map_signature(path)
            self.assertNotEqual(before, after)


class SecretRotationTest(unittest.TestCase):
    def test_accepts_current_and_previous(self):
        self.assertEqual(
            server_bridge.SECRETS[:2],
            ["unit-test-secret-0123456789", "unit-test-previous-0123456789"],
        )
        self.assertTrue(server_bridge._secret_matches("unit-test-secret-0123456789"))
        self.assertTrue(server_bridge._secret_matches("unit-test-previous-0123456789"))

    def test_rejects_wrong_empty_and_non_ascii(self):
        self.assertFalse(server_bridge._secret_matches("wrong"))
        self.assertFalse(server_bridge._secret_matches(""))
        self.assertFalse(server_bridge._secret_matches("\u00e9"))

    def test_load_secrets_requires_a_tunnel_secret_without_the_legacy_flag(self):
        with self.assertRaises(ValueError):
            server_bridge.load_secrets({})

    def test_load_secrets_legacy_flag_accepts_the_upstream_secret(self):
        secrets, legacy = server_bridge.load_secrets({
            "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL": "1",
            "GATEWAY_UPSTREAM_SECRET": "unit-test-secret-0123456789",
        })
        self.assertEqual(secrets, ["unit-test-secret-0123456789"])
        self.assertTrue(legacy)

    def test_load_secrets_strict_rejects_the_legacy_flag(self):
        with self.assertRaises(ValueError):
            server_bridge.load_secrets({
                "GATEWAY_STRICT_STARTUP": "true",
                "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL": "true",
                "GATEWAY_UPSTREAM_SECRET": "unit-test-secret-0123456789",
            })

    def test_load_secrets_rejects_placeholder_previous(self):
        with self.assertRaises(ValueError):
            server_bridge.load_secrets({
                "GATEWAY_TUNNEL_SECRET": "unit-test-secret-0123456789",
                "GATEWAY_TUNNEL_SECRET_PREVIOUS": "changeme",
            })


class EffectiveMaxAgeTest(unittest.TestCase):
    def test_disabled_returns_configured_age(self):
        self.assertEqual(
            server_bridge.effective_max_age(1800, 100, 1000, False), 1800
        )

    def test_token_exp_earlier_caps(self):
        self.assertEqual(
            server_bridge.effective_max_age(1800, 1060, 1000, True), 70
        )

    def test_token_exp_later_keeps_max_age(self):
        self.assertEqual(
            server_bridge.effective_max_age(60, 5000, 1000, True), 60
        )

    def test_zero_max_age_uses_token_exp(self):
        self.assertEqual(
            server_bridge.effective_max_age(0, 1060, 1000, True), 70
        )

    def test_expired_token_returns_zero(self):
        self.assertEqual(
            server_bridge.effective_max_age(1800, 900, 1000, True), 0
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
