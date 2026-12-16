import json
import re
from pathlib import Path

import pytest

from app.config import Settings
from app.models.api import RouteIn, S3In
from app.models.db import Service
from app.services.gateway import (
    CommandRunner,
    GatewayConflict,
    GatewayError,
    GatewayManager,
)
from app.services.routes import (
    ValidationError,
    render_document,
    validate_route,
    validate_volumes,
)


def route(**overrides):
    body = {
        "prefix": "/demo",
        "kind": "http",
        "upstream": "http://backend:8080",
        "roles": ["svc-demo-read"],
    }
    body.update(overrides)
    return RouteIn(**body)


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"prefix": "/"}, "route.prefix"),
        ({"prefix": "demo"}, "route.prefix"),
        ({"prefix": "/demo/../x"}, "route.prefix"),
        ({"upstream": "http://backend:8080/path"}, "route.upstream"),
        ({"upstream": "ftp://backend:8080"}, "route.upstream"),
        ({"allow_all_authenticated": True}, "route.allow_all_authenticated"),
        (
            {"kind": "ws", "ws_upstream": "http://ws:8080", "profile": "default"},
            "route.profile",
        ),
        (
            {"kind": "ws", "ws_upstream": "http://ws:8080", "profile": "bulk"},
            "route.profile",
        ),
        (
            {"kind": "ws", "ws_upstream": "http://ws:8080", "roles": []},
            "route.roles",
        ),
        (
            {
                "kind": "s3",
                "upstream": None,
                "roles": [],
                "s3": {
                    "endpoint": "http://minio:9000",
                    "bucket": "b",
                    "signing": True,
                    "access_key_env": "ACCESS",
                    "secret_key_env": "SECRET",
                },
            },
            "route.roles",
        ),
        (
            {
                "kind": "s3",
                "upstream": None,
                "strip_prefix": True,
                "s3": {"endpoint": "http://minio:9000", "bucket": "b"},
            },
            "route.strip_prefix",
        ),
        (
            {
                "kind": "s3",
                "upstream": None,
                "app_subpath": True,
                "s3": {"endpoint": "http://minio:9000", "bucket": "b"},
            },
            "route.app_subpath",
        ),
        (
            {
                "kind": "s3",
                "upstream": None,
                "s3": {
                    "endpoint": "http://minio:9000",
                    "bucket": "b",
                    "signing": True,
                    "access_key_env": "bad-name",
                    "secret_key_env": "SECRET",
                },
                "roles": ["svc-demo-read"],
            },
            "route.s3.access_key_env",
        ),
    ],
)
def test_invalid_routes(params, field):
    with pytest.raises(ValidationError) as caught:
        validate_route(route(**params))
    assert caught.value.field == field


@pytest.mark.parametrize(
    "upstream",
    [
        "http://127.0.0.1:8080",
        "http://127.10.20.30:8080",
        "http://0.0.0.0:8080",
        "http://169.254.169.254:80",
        "http://100.100.100.200:80",
        "http://[::1]:8080",
        "http://[::]:8080",
        "http://[fe80::1]:8080",
        "http://[::ffff:127.0.0.1]:8080",
        "http://localhost:8080",
        "http://LOCALHOST:8080",
        "http://localhost.:8080",
        "http://localhost.localdomain:8080",
        "http://api.localhost:8080",
        "http://metadata:80",
        "http://metadata.google.internal",
        "http://instance-data:80",
    ],
)
def test_upstream_rejects_loopback_link_local_and_metadata(upstream):
    with pytest.raises(ValidationError) as caught:
        validate_route(route(upstream=upstream))
    assert caught.value.field == "route.upstream"
    assert "loopback, link-local or metadata" in caught.value.message


def test_ws_upstream_rejects_blocked_host():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="ws",
                upstream=None,
                ws_upstream="http://127.0.0.1:8080",
                roles=["db-tunnel"],
            )
        )
    assert caught.value.field == "route.ws_upstream"


def test_s3_endpoint_rejects_blocked_host():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="s3",
                upstream=None,
                roles=["assets-reader"],
                s3=S3In(endpoint="http://metadata.google.internal", bucket="assets"),
            )
        )
    assert caught.value.field == "route.s3.endpoint"


@pytest.mark.parametrize(
    "upstream",
    [
        "http://backend:8080/${TOKEN}",
        "http://backend:8080/$TOKEN",
        "http://backend:8080/{TOKEN}",
        "http://backend:8080/}",
    ],
)
def test_upstream_rejects_gateway_template_characters(upstream):
    with pytest.raises(ValidationError) as caught:
        validate_route(route(upstream=upstream))
    assert caught.value.field == "route.upstream"
    assert "template characters" in caught.value.message


def test_ws_upstream_rejects_gateway_template_characters():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="ws",
                upstream=None,
                ws_upstream="http://ws:8080/${TOKEN}",
                roles=["db-tunnel"],
            )
        )
    assert caught.value.field == "route.ws_upstream"
    assert "template characters" in caught.value.message


def test_s3_endpoint_rejects_gateway_template_characters():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="s3",
                upstream=None,
                roles=["assets-reader"],
                s3=S3In(endpoint="http://minio:9000/${TOKEN}", bucket="assets"),
            )
        )
    assert caught.value.field == "route.s3.endpoint"
    assert "template characters" in caught.value.message


def test_panel_rejects_root_prefix_that_gateway_normalizes_to_a_catch_all():
    # routes.json values are interpolated by the gateway. router.lua strips
    # trailing slashes, so "/" becomes the empty prefix, which matches every
    # path. The panel deliberately refuses root prefixes; do not change the
    # gateway normalization without revisiting this difference.
    with pytest.raises(ValidationError) as caught:
        validate_route(route(prefix="/"))
    assert caught.value.field == "route.prefix"


@pytest.mark.parametrize(
    "upstream",
    [
        "http://backend:8080",
        "https://api.example.com",
        "http://minio:9000",
        "http://assets.internal:9000",
        "http://127.0.0.1.example.com:8080",
        "http://private-service",
    ],
)
def test_upstream_allows_regular_and_internal_hostnames(upstream):
    normalized = validate_route(route(upstream=upstream))
    assert normalized["upstream"] == upstream


def test_s3_endpoint_allows_regular_hostname():
    normalized = validate_route(
        route(
            kind="s3",
            upstream=None,
            roles=["assets-reader"],
            s3=S3In(endpoint="https://s3.example.com", bucket="assets"),
        )
    )
    assert normalized["s3"]["endpoint"] == "https://s3.example.com"


@pytest.mark.parametrize(
    "spec",
    [
        "C:\\data:/data",
        "\\\\server\\share:/data",
        "/absolute:/data",
        "data/../x:/data",
        "data/file:/data",
    ],
)
def test_volume_sources_are_contained(spec):
    with pytest.raises(ValidationError):
        validate_volumes([spec])


@pytest.mark.parametrize(
    "spec",
    [
        "./../escape:/data",
        "./data/../../escape:/data",
        "..:/data",
        "../escape:/data",
        "C:/data:/data",
        "//server/share:/data",
        "~/data:/data",
        "./data\\file:/data",
    ],
)
def test_volume_sources_reject_additional_escape_forms(spec):
    with pytest.raises(ValidationError):
        validate_volumes([spec])


def test_volume_sources_accept_named_and_relative():
    assert validate_volumes(["data:/data", "./data:/data"]) == ["data:/data", "./data:/data"]


def test_valid_http_route_defaults():
    normalized = validate_route(route())
    assert normalized["kind"] == "http"
    assert normalized["profile"] == "default"
    assert normalized["prefix"] == "/demo"
    assert normalized["upstream"] == "http://backend:8080"


def test_valid_http_route_bulk_profile():
    normalized = validate_route(route(profile="bulk"))
    assert normalized["kind"] == "http"
    assert normalized["profile"] == "bulk"


def test_valid_http_route_with_ws_upstream():
    normalized = validate_route(
        route(
            profile="bulk",
            ws_upstream="http://wsbackend:8080",
            strip_prefix=True,
        )
    )
    assert normalized["kind"] == "http"
    assert normalized["upstream"] == "http://backend:8080"
    assert normalized["ws_upstream"] == "http://wsbackend:8080"
    assert normalized["profile"] == "bulk"
    assert normalized["strip_prefix"] is True


def test_http_route_with_ws_upstream_requires_auth_decision():
    with pytest.raises(ValidationError) as caught:
        validate_route(route(ws_upstream="http://wsbackend:8080", roles=[]))
    assert caught.value.field == "route.roles"
    assert "ws_upstream" in caught.value.message


def test_http_route_with_ws_upstream_accepts_allow_all():
    normalized = validate_route(
        route(ws_upstream="http://wsbackend:8080", roles=[], allow_all_authenticated=True)
    )
    assert normalized["ws_upstream"] == "http://wsbackend:8080"
    assert normalized["allow_all_authenticated"] is True


def test_http_ws_upstream_rejects_blocked_host():
    with pytest.raises(ValidationError) as caught:
        validate_route(route(ws_upstream="http://127.0.0.1:8080"))
    assert caught.value.field == "route.ws_upstream"


def test_app_subpath_implies_strip_prefix_on_http_and_ws():
    http = validate_route(route(app_subpath=True, strip_prefix=False))
    assert http["app_subpath"] is True
    assert http["strip_prefix"] is True

    ws = validate_route(
        route(
            kind="ws",
            ws_upstream="http://ws:8080",
            upstream=None,
            roles=["db-tunnel"],
            app_subpath=True,
            strip_prefix=False,
        )
    )
    assert ws["app_subpath"] is True
    assert ws["strip_prefix"] is True


def test_s3_route_forces_app_subpath_and_strip_prefix_off():
    normalized = validate_route(
        route(
            kind="s3",
            upstream=None,
            roles=["assets-reader"],
            s3=S3In(endpoint="http://minio:9000", bucket="assets"),
        )
    )
    assert normalized["app_subpath"] is False
    assert normalized["strip_prefix"] is False


def test_render_document_emits_app_subpath_and_strip_prefix():
    service = Service(
        slug="subpath",
        name="Subpath",
        image="nginx:1.27",
        internal_port=80,
        prefix="/subpath",
        kind="http",
        upstream="http://subpath:8080",
        strip_prefix=True,
        app_subpath=True,
        roles='["svc-subpath-read"]',
        enabled=True,
        version=1,
    )

    document = render_document([service])

    assert document[0]["app_subpath"] is True
    assert document[0]["strip_prefix"] is True


def test_render_document_emits_http_ws_upstream():
    service = Service(
        slug="mixed",
        name="Mixed",
        image="nginx:1.27",
        internal_port=80,
        prefix="/mixed",
        kind="http",
        upstream="http://mixed:8080",
        ws_upstream="http://mixed-ws:8080",
        profile="bulk",
        strip_prefix=True,
        roles='["svc-mixed-read"]',
        enabled=True,
        version=1,
    )

    document = render_document([service])

    assert document[0]["upstream"] == "http://mixed:8080"
    assert document[0]["ws_upstream"] == "http://mixed-ws:8080"
    assert document[0]["profile"] == "bulk"
    assert document[0]["strip_prefix"] is True


def test_valid_ws_route_forces_stream_and_roles():
    normalized = validate_route(
        route(kind="ws", ws_upstream="http://ws:8080", upstream=None, roles=["db-tunnel"])
    )
    assert normalized["profile"] == "stream"
    assert normalized["ws_upstream"] == "http://ws:8080"
    assert normalized["upstream"] is None


def test_valid_signing_s3_route_uses_env_names():
    normalized = validate_route(
        route(
            kind="s3",
            upstream=None,
            s3=S3In(
                endpoint="http://minio:9000",
                bucket="assets",
                signing=True,
                access_key_env="MINIO_ACCESS_KEY",
                secret_key_env="MINIO_SECRET_KEY",
            ),
            roles=[],
            allow_all_authenticated=True,
        )
    )
    assert normalized["s3"]["access_key_env"] == "MINIO_ACCESS_KEY"
    assert normalized["s3"]["signing"] is True


def test_render_document_golden():
    http = Service(
        slug="alpha",
        name="Alpha",
        image="nginx:1.27",
        internal_port=80,
        prefix="/alpha",
        kind="http",
        upstream="http://alpha:8080",
        roles='["svc-alpha-read"]',
        write_roles='["svc-alpha-write"]',
        enabled=True,
        version=1,
    )
    ws = Service(
        slug="beta",
        name="Beta",
        image="nginx:1.27",
        internal_port=80,
        prefix="/beta",
        kind="ws",
        ws_upstream="http://beta-ws:8080",
        upstream="http://beta:8080",
        profile="stream",
        roles='["db-tunnel"]',
        enabled=True,
        version=1,
    )
    s3 = Service(
        slug="gamma",
        name="Gamma",
        image="nginx:1.27",
        internal_port=80,
        prefix="/gamma",
        kind="s3",
        s3_endpoint="http://minio:9000",
        s3_bucket="assets",
        s3_signing=True,
        s3_region="us-east-1",
        s3_access_key_env="MINIO_ACCESS_KEY",
        s3_secret_key_env="MINIO_SECRET_KEY",
        roles='["assets-reader"]',
        enabled=True,
        version=1,
    )
    disabled = Service(
        slug="delta",
        name="Delta",
        image="nginx:1.27",
        internal_port=80,
        prefix="/delta",
        kind="http",
        upstream="http://delta:8080",
        enabled=False,
        version=1,
    )

    document = render_document([s3, http, disabled, ws])

    assert [item["name"] for item in document] == ["alpha", "beta", "gamma"]
    assert document[0]["prefix"] == "/alpha"
    assert document[0]["roles"] == ["svc-alpha-read"]
    assert document[0]["write_roles"] == ["svc-alpha-write"]
    assert document[1]["profile"] == "stream"
    assert document[1]["ws_upstream"] == "http://beta-ws:8080"
    assert document[2]["s3"]["access_key"] == "${MINIO_ACCESS_KEY}"
    assert document[2]["s3"]["secret_key"] == "${MINIO_SECRET_KEY}"
    assert "delta" not in [item["name"] for item in document]


def _assert_router_contract(route: dict) -> None:
    assert re.match(r"^[A-Za-z0-9_-]+$", route["name"])
    assert route["prefix"].startswith("/")
    assert route["prefix"] == "/" or not route["prefix"].endswith("/")
    for field in ("roles", "write_roles"):
        if field in route:
            assert isinstance(route[field], list) and route[field]
            assert all(isinstance(role, str) and role for role in route[field])
    if "strip_prefix" in route:
        assert route["strip_prefix"] is True
        assert "s3" not in route
    if "app_subpath" in route:
        assert route["app_subpath"] is True
        assert "s3" not in route
        assert route.get("strip_prefix") is True
    if "profile" in route:
        assert route["profile"] in ("default", "bulk", "stream")
        assert "s3" not in route
    assert "upstream" in route or "ws_upstream" in route or "s3" in route
    if route.get("profile") == "bulk":
        assert "upstream" in route
    if "ws_upstream" in route:
        assert route.get("roles") or route.get("allow_all_authenticated") is True
    for key in ("upstream", "ws_upstream"):
        if key in route:
            assert re.match(r"^https?://[^/]+$", route[key])
    s3 = route.get("s3")
    if s3 is not None:
        assert "upstream" not in route
        assert "ws_upstream" not in route
        assert "profile" not in route
        assert re.match(r"^https?://[^/]+$", s3["endpoint"])
        assert s3["bucket"]
        if s3.get("signing"):
            assert route.get("roles") or route.get("allow_all_authenticated") is True


def test_render_document_contract_matches_gateway_router():
    http = Service(
        slug="contract-http",
        name="Contract HTTP",
        image="nginx:1.27",
        internal_port=80,
        prefix="/contract-http",
        kind="http",
        upstream="http://contract-http:8080",
        strip_prefix=True,
        roles='["svc-contract-http-read"]',
        enabled=True,
        version=1,
    )
    open_http = Service(
        slug="contract-open",
        name="Contract Open",
        image="nginx:1.27",
        internal_port=80,
        prefix="/contract-open",
        kind="http",
        upstream="http://contract-open:8080",
        roles="[]",
        allow_all_authenticated=True,
        enabled=True,
        version=1,
    )
    ws = Service(
        slug="contract-ws",
        name="Contract WS",
        image="nginx:1.27",
        internal_port=80,
        prefix="/contract-ws",
        kind="ws",
        ws_upstream="http://contract-ws:8080",
        profile="stream",
        roles='["svc-contract-ws-tunnel"]',
        enabled=True,
        version=1,
    )
    s3 = Service(
        slug="contract-s3",
        name="Contract S3",
        image="nginx:1.27",
        internal_port=80,
        prefix="/contract-s3",
        kind="s3",
        s3_endpoint="http://minio:9000",
        s3_bucket="assets",
        s3_signing=True,
        s3_access_key_env="MINIO_ACCESS_KEY",
        s3_secret_key_env="MINIO_SECRET_KEY",
        strip_prefix=False,
        app_subpath=False,
        roles='["assets-reader"]',
        enabled=True,
        version=1,
    )

    document = render_document([http, open_http, ws, s3])

    by_name = {item["name"]: item for item in document}
    for route in document:
        _assert_router_contract(route)

    assert "strip_prefix" not in by_name["contract-s3"]
    assert "app_subpath" not in by_name["contract-s3"]
    assert "roles" not in by_name["contract-open"]
    assert by_name["contract-open"]["allow_all_authenticated"] is True
    assert by_name["contract-http"]["roles"] == ["svc-contract-http-read"]
    assert by_name["contract-ws"]["profile"] == "stream"


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self.timeouts = []

    def run(self, args, timeout):
        self.calls.append(args)
        self.timeouts.append(timeout)
        if not self.results:
            raise AssertionError(f"unexpected command: {args}")
        return self.results.pop(0)


def manager(tmp_path: Path, results):
    settings = Settings(
        _env_file=None,
        gateway_routes_path=str(tmp_path / "routes.json"),
        gateway_container="gw-test",
        gateway_timeout_seconds=2,
        gateway_health_timeout_seconds=2,
    )
    runner = FakeRunner(results)
    return GatewayManager(settings=settings, runner=runner), runner


def ok(output=""):
    from app.services.gateway import CommandResult

    return CommandResult(0, output)


def test_gateway_commands_use_configured_timeouts_and_bounded_health_probe(tmp_path):
    settings = Settings(
        _env_file=None,
        gateway_routes_path=str(tmp_path / "routes.json"),
        gateway_container="gw-timeout",
        gateway_timeout_seconds=7,
        gateway_health_timeout_seconds=3,
    )
    runner = FakeRunner([ok("syntax ok"), ok("reloaded"), ok("ok")])
    gateway = GatewayManager(settings=settings, runner=runner)

    gateway.apply([{"name": "new"}])

    assert runner.timeouts == [7, 7, 3]
    health = runner.calls[2]
    assert health[:2] == ["exec", "gw-timeout"]
    assert health[health.index("-T") + 1] == "3"
    assert "--tries=1" in health


def test_manager_validate_restores_previous_file(tmp_path):
    from app.services.gateway import CommandResult

    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]', encoding="utf-8")
    gateway, runner = manager(tmp_path, [ok("syntax ok")])

    result = gateway.validate([{"name": "new"}])

    assert result.valid is True
    assert path.read_text(encoding="utf-8") == '[{"name":"old"}]'
    assert (tmp_path / "routes.json.bak").read_text(encoding="utf-8") == '[{"name":"old"}]'
    assert runner.calls[0][:2] == ["exec", "gw-test"]


def test_manager_apply_writes_file_and_backup(tmp_path):
    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]', encoding="utf-8")
    gateway, _ = manager(tmp_path, [ok("syntax ok"), ok("reloaded"), ok("ok")])

    result = gateway.apply([{"name": "new"}])

    assert result.applied is True
    assert result.health == "ok"
    assert result.route_count == 1
    assert result.preserved == ["old"]
    assert result.preserved_count == 1
    assert path.read_text(encoding="utf-8").find('"new"') != -1
    assert (tmp_path / "routes.json.bak").read_text(encoding="utf-8") == '[{"name":"old"}]'
    manifest = json.loads((tmp_path / "routes.json.managed").read_text(encoding="utf-8"))
    assert manifest == {"version": 1, "names": ["new"]}


def test_manager_apply_rolls_back_on_test_failure(tmp_path):
    from app.services.gateway import CommandResult

    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]', encoding="utf-8")
    gateway, runner = manager(tmp_path, [CommandResult(1, "bad config"), ok("reloaded")])

    with pytest.raises(GatewayError) as caught:
        gateway.apply([{"name": "new"}])

    assert caught.value.rolled_back is True
    assert "bad config" in caught.value.output
    assert path.read_text(encoding="utf-8") == '[{"name":"old"}]'
    assert not (tmp_path / "routes.json.managed").exists()
    assert len(runner.calls) == 2


def test_manager_apply_rolls_back_on_reload_failure(tmp_path):
    from app.services.gateway import CommandResult

    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]', encoding="utf-8")
    gateway, runner = manager(
        tmp_path,
        [ok("syntax ok"), CommandResult(1, "reload failed"), ok("rolled back")],
    )

    with pytest.raises(GatewayError) as caught:
        gateway.apply([{"name": "new"}])

    assert caught.value.rolled_back is True
    assert "reload failed" in caught.value.output
    assert path.read_text(encoding="utf-8") == '[{"name":"old"}]'
    assert not (tmp_path / "routes.json.managed").exists()
    assert len(runner.calls) == 3


def test_manager_apply_rolls_back_on_health_failure(tmp_path):
    path = tmp_path / "routes.json"
    path.write_text('[{"name":"old"}]', encoding="utf-8")
    gateway, runner = manager(
        tmp_path,
        [ok("syntax ok"), ok("reloaded"), ok("down"), ok("rolled back")],
    )

    with pytest.raises(GatewayError) as caught:
        gateway.apply([{"name": "new"}])

    assert caught.value.rolled_back is True
    assert path.read_text(encoding="utf-8") == '[{"name":"old"}]'
    assert not (tmp_path / "routes.json.managed").exists()
    assert len(runner.calls) == 4


def test_first_apply_preserves_standalone_routes_and_writes_panel_manifest(tmp_path):
    path = tmp_path / "routes.json"
    standalone = [
        {"name": "assets", "prefix": "/assets"},
        {"name": "elasticsearch", "prefix": "/es"},
    ]
    path.write_text(json.dumps(standalone), encoding="utf-8")
    gateway, _ = manager(tmp_path, [ok("syntax ok"), ok("reloaded"), ok("ok")])

    result = gateway.apply([{"name": "alpha", "prefix": "/alpha"}])

    written = json.loads(path.read_text(encoding="utf-8"))
    assert [entry["name"] for entry in written] == ["assets", "elasticsearch", "alpha"]
    assert result.route_count == 1
    assert result.preserved == ["assets", "elasticsearch"]
    assert result.preserved_count == 2
    manifest = json.loads((tmp_path / "routes.json.managed").read_text(encoding="utf-8"))
    assert manifest == {"version": 1, "names": ["alpha"]}


def test_subsequent_apply_removes_stale_panel_route_and_keeps_unmanaged(tmp_path):
    path = tmp_path / "routes.json"
    path.write_text(
        json.dumps(
            [
                {"name": "assets", "prefix": "/assets"},
                {"name": "old-panel", "prefix": "/old"},
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "routes.json.managed").write_text(
        json.dumps({"version": 1, "names": ["old-panel"]}),
        encoding="utf-8",
    )
    gateway, _ = manager(tmp_path, [ok("syntax ok"), ok("reloaded"), ok("ok")])

    result = gateway.apply([{"name": "new-panel", "prefix": "/new"}])

    written = json.loads(path.read_text(encoding="utf-8"))
    assert [entry["name"] for entry in written] == ["assets", "new-panel"]
    assert result.preserved == ["assets"]
    manifest = json.loads((tmp_path / "routes.json.managed").read_text(encoding="utf-8"))
    assert manifest == {"version": 1, "names": ["new-panel"]}


def test_panel_route_conflict_with_unmanaged_route_writes_nothing(tmp_path):
    path = tmp_path / "routes.json"
    original = json.dumps([{"name": "assets", "prefix": "/assets"}])
    path.write_text(original, encoding="utf-8")
    manifest_path = tmp_path / "routes.json.managed"
    manifest = json.dumps({"version": 1, "names": ["old-panel"]})
    manifest_path.write_text(manifest, encoding="utf-8")
    gateway, runner = manager(tmp_path, [])

    with pytest.raises(GatewayConflict) as caught:
        gateway.apply([{"name": "assets", "prefix": "/assets"}])

    assert caught.value.conflicts == ["assets"]
    assert path.read_text(encoding="utf-8") == original
    assert manifest_path.read_text(encoding="utf-8") == manifest
    assert not (tmp_path / "routes.json.bak").exists()
    assert not (tmp_path / "routes.json.managed.bak").exists()
    assert runner.calls == []


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        '{"name": "assets"}',
        "[1]",
        '[{"prefix": "/assets"}]',
        '[{"name": 1}]',
        '[{"name": "same"}, {"name": "same"}]',
    ],
    ids=["invalid-json", "not-an-array", "non-object", "missing-name", "non-string-name", "duplicate"],
)
def test_malformed_existing_routes_are_refused_without_writes(tmp_path, raw):
    path = tmp_path / "routes.json"
    path.write_text(raw, encoding="utf-8")
    gateway, runner = manager(tmp_path, [])

    with pytest.raises(GatewayConflict) as caught:
        gateway.apply([{"name": "panel", "prefix": "/panel"}])

    assert caught.value.conflicts == []
    assert path.read_text(encoding="utf-8") == raw
    assert not (tmp_path / "routes.json.managed").exists()
    assert not (tmp_path / "routes.json.bak").exists()
    assert runner.calls == []


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        '{"version": 2, "names": []}',
        '{"version": 1}',
        '{"version": 1, "names": "alpha"}',
        '{"version": 1, "names": [1]}',
        '{"version": 1, "names": ["same", "same"]}',
    ],
    ids=[
        "invalid-json",
        "not-an-object",
        "wrong-version",
        "missing-names",
        "names-not-a-list",
        "invalid-name",
        "duplicate-names",
    ],
)
def test_malformed_manifest_is_refused_without_writes(tmp_path, raw):
    path = tmp_path / "routes.json"
    original = json.dumps([{"name": "assets", "prefix": "/assets"}])
    path.write_text(original, encoding="utf-8")
    manifest_path = tmp_path / "routes.json.managed"
    manifest_path.write_text(raw, encoding="utf-8")
    gateway, runner = manager(tmp_path, [])

    with pytest.raises(GatewayConflict) as caught:
        gateway.apply([{"name": "panel", "prefix": "/panel"}])

    assert caught.value.conflicts == []
    assert path.read_text(encoding="utf-8") == original
    assert manifest_path.read_text(encoding="utf-8") == raw
    assert not (tmp_path / "routes.json.bak").exists()
    assert runner.calls == []


def test_validate_merges_without_persisting_the_manifest(tmp_path):
    path = tmp_path / "routes.json"
    original = json.dumps([{"name": "assets", "prefix": "/assets"}])
    path.write_text(original, encoding="utf-8")

    class SnapshotRunner(FakeRunner):
        def __init__(self, results, route_file):
            super().__init__(results)
            self.route_file = route_file
            self.snapshots = []

        def run(self, args, timeout):
            self.snapshots.append(self.route_file.read_text(encoding="utf-8"))
            return super().run(args, timeout)

    settings = Settings(
        _env_file=None,
        gateway_routes_path=str(path),
        gateway_container="gw-test",
        gateway_timeout_seconds=2,
        gateway_health_timeout_seconds=2,
    )
    runner = SnapshotRunner([ok("syntax ok")], path)
    gateway = GatewayManager(settings=settings, runner=runner)

    result = gateway.validate([{"name": "panel", "prefix": "/panel"}])

    assert result.valid is True
    tested = json.loads(runner.snapshots[0])
    assert [entry["name"] for entry in tested] == ["assets", "panel"]
    assert path.read_text(encoding="utf-8") == original
    assert not (tmp_path / "routes.json.managed").exists()


def test_manager_apply_rolls_back_routes_and_manifest_on_failure(tmp_path):
    from app.services.gateway import CommandResult

    path = tmp_path / "routes.json"
    original_routes = json.dumps(
        [{"name": "assets", "prefix": "/assets"}, {"name": "old-panel", "prefix": "/old"}]
    )
    path.write_text(original_routes, encoding="utf-8")
    manifest_path = tmp_path / "routes.json.managed"
    original_manifest = json.dumps({"version": 1, "names": ["old-panel"]})
    manifest_path.write_text(original_manifest, encoding="utf-8")
    gateway, runner = manager(tmp_path, [CommandResult(1, "bad config"), ok("reloaded")])

    with pytest.raises(GatewayError):
        gateway.apply([{"name": "new-panel", "prefix": "/new"}])

    assert path.read_text(encoding="utf-8") == original_routes
    assert manifest_path.read_text(encoding="utf-8") == original_manifest
    assert (tmp_path / "routes.json.bak").read_text(encoding="utf-8") == original_routes
    assert (
        tmp_path / "routes.json.managed.bak"
    ).read_text(encoding="utf-8") == original_manifest
    assert len(runner.calls) == 2


def test_manager_apply_manifest_write_failure_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "routes.json"
    original = json.dumps([{"name": "old"}])
    path.write_text(original, encoding="utf-8")
    gateway, runner = manager(tmp_path, [ok("rolled back")])
    original_write = gateway._write_atomic

    def failing_write(target, content):
        if target == gateway.manifest_path:
            raise OSError("disk full")
        original_write(target, content)

    monkeypatch.setattr(gateway, "_write_atomic", failing_write)

    with pytest.raises(GatewayError) as caught:
        gateway.apply([{"name": "new"}])

    assert caught.value.rolled_back is True
    assert "route ownership manifest" in str(caught.value)
    assert path.read_text(encoding="utf-8") == original
    assert not (tmp_path / "routes.json.managed").exists()
    assert len(runner.calls) == 1


def test_command_runner_missing_binary(tmp_path):
    runner = CommandRunner(str(tmp_path / "does-not-exist"))
    with pytest.raises(GatewayError):
        runner.run(["version"], timeout=1)

def test_presigned_passthrough_requires_presigned():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="s3",
                upstream=None,
                s3=S3In(
                    endpoint="http://minio:9000",
                    bucket="assets",
                    presigned_passthrough=True,
                ),
            )
        )

    assert caught.value.field == "route.s3.presigned_passthrough"


def test_presigned_rejects_virtual_host():
    with pytest.raises(ValidationError) as caught:
        validate_route(
            route(
                kind="s3",
                upstream=None,
                s3=S3In(
                    endpoint="http://minio:9000",
                    bucket="assets",
                    presigned=True,
                    virtual_host=True,
                ),
            )
        )

    assert caught.value.field == "route.s3.virtual_host"


def test_presigned_flags_are_rendered():
    normalized = validate_route(
        route(
            kind="s3",
            upstream=None,
            s3=S3In(
                endpoint="http://minio:9000",
                bucket="assets",
                presigned=True,
                presigned_passthrough=True,
            ),
        )
    )

    assert normalized["s3"]["presigned"] is True
    assert normalized["s3"]["presigned_passthrough"] is True
