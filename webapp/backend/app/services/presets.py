"""Create-form presets.

A preset is independent of managed/unmanaged: the only difference is whether the
panel fills `image`. Image tags are resolved through the local Docker CLI so the
form does not ship stale hard-coded versions. The candidate order starts from the
current LTS line; if Docker or the registry is unreachable, the preferred LTS
tag is kept instead of a non-LTS `latest`.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from app.config import get_settings
from app.services.process import ProcessError, run_process

_LOCAL_TIMEOUT = 2
_REMOTE_TIMEOUT = 5
_RESOLVE_BUDGET_SECONDS = 8.0

PRESETS = [
    {
        "id": "minio",
        "name": "MinIO",
        "description": "S3 bucket route, presigned bucket route, whole-service S3 tunnel, and console",
        "logo": "minio",
        "candidates": ("bitnamilegacy/minio:latest",),
        "endpoints": [
            {
                "name": "default", "internal_port": 9000, "prefix": "/{slug}/assets",
                "kind": "s3", "allow_all_authenticated": True,
                "tunnel_enabled": False,
                "s3": {"endpoint": "http://{slug}:9000", "bucket": "assets",
                       "signing": True, "virtual_host": False,
                       "region": "us-east-1"},
            },
            {
                "name": "presigned", "internal_port": 9000,
                "prefix": "/{slug}/data", "kind": "s3",
                "allow_all_authenticated": True, "tunnel_enabled": False,
                "s3": {"endpoint": "http://{slug}:9000", "bucket": "assets",
                       "signing": True, "virtual_host": False,
                       "presigned": True, "presigned_passthrough": True,
                       "region": "us-east-1"},
            },
            {
                "name": "service", "internal_port": 9000,
                "prefix": "/{slug}/service", "kind": "tcp",
                "tunnel_enabled": True,
            },
            {
                "name": "console", "internal_port": 9001,
                "prefix": "/{slug}/console", "kind": "http",
                "upstream": "http://{slug}:9001",
                "ws_upstream": "http://{slug}:9001",
                "login": True, "app_subpath": True, "strip_prefix": True,
                "profile": "bulk", "allow_all_authenticated": True,
            },
        ],
    },
    {
        "id": "mongodb",
        "name": "MongoDB",
        "description": "Tunnel-only MongoDB endpoint",
        "logo": "mongodb",
        "candidates": ("mongo:8.0", "mongo:8", "mongo:7.0", "mongo:latest"),
        "endpoints": [
            {"name": "default", "internal_port": 27017, "prefix": "/{slug}",
             "kind": "tcp", "tunnel_enabled": True},
        ],
    },
    {
        "id": "redis",
        "name": "Redis",
        "description": "Tunnel-only Redis endpoint",
        "logo": "redis",
        "candidates": ("redis:7.4", "redis:7.2", "redis:7", "redis:latest"),
        "endpoints": [
            {"name": "default", "internal_port": 6379, "prefix": "/{slug}",
             "kind": "tcp", "tunnel_enabled": True},
        ],
    },
    {
        "id": "elasticsearch",
        "name": "Elasticsearch",
        "description": "HTTP route with gateway browser login",
        "logo": "elasticsearch",
        "candidates": (
            "docker.elastic.co/elasticsearch/elasticsearch:8.19.0",
            "docker.elastic.co/elasticsearch/elasticsearch:8.18.8",
            "docker.elastic.co/elasticsearch/elasticsearch:8.17.0",
            "docker.elastic.co/elasticsearch/elasticsearch:8.16.0",
            "docker.elastic.co/elasticsearch/elasticsearch:8.15.0",
            "docker.elastic.co/elasticsearch/elasticsearch:8.14.3",
        ),
        "endpoints": [
            {
                "name": "default", "internal_port": 9200,
                "prefix": "/{slug}", "kind": "http",
                "upstream": "http://{slug}:9200", "login": True,
                "allow_all_authenticated": True,
            },
        ],
    },
]


def _docker_available(image: str) -> bool | None:
    """Whether Docker can see the tag.

    ``True`` means the tag exists locally or in the registry, ``False`` means it
    is definitively missing, and ``None`` means the probe could not decide
    because Docker or the registry timed out. Unknown results must not make the
    resolver skip to an older tag.
    """
    settings = get_settings()
    try:
        local = run_process(settings.docker_binary, ["image", "inspect", image],
                            timeout=_LOCAL_TIMEOUT)
        if local.returncode == 0:
            return True
        if local.returncode == 124:
            return None
        remote = run_process(settings.docker_binary, ["manifest", "inspect", image],
                             timeout=_REMOTE_TIMEOUT)
        if remote.returncode == 0:
            return True
        if remote.returncode == 124:
            return None
        if _is_missing_manifest(remote.output):
            return False
        # Rate limits, auth failures and registry outages say nothing about
        # whether the tag exists, so keep the preferred LTS tag.
        return None
    except (ProcessError, OSError):
        return None


def _is_missing_manifest(output: str) -> bool:
    lowered = output.lower()
    return "manifest unknown" in lowered or "no such manifest" in lowered


@lru_cache(maxsize=32)
def _resolve(candidates: tuple[str, ...]) -> tuple[str, str]:
    """Pick the newest candidate Docker can see.

    Candidates are ordered newest LTS line first. When Docker or the registry is
    unreachable, keep the preferred LTS tag rather than falling through to a
    non-LTS `latest` tag. The total probe time is bounded so the create form is
    not held open on a slow registry.
    """
    deadline = time.monotonic() + _RESOLVE_BUDGET_SECONDS
    for image in candidates:
        if time.monotonic() >= deadline:
            break
        status = _docker_available(image)
        if status is True:
            return image, "docker"
        if status is None:
            break
    return candidates[0], "fallback"


def _resolve_preset(preset: dict) -> dict:
    image, source = _resolve(tuple(preset["candidates"]))
    return {
        "id": preset["id"],
        "name": preset["name"],
        "description": preset["description"],
        "logo": preset["logo"],
        "image": image,
        "image_source": source,
        "command": preset.get("command"),
        "endpoints": preset["endpoints"],
    }


def list_presets() -> list[dict]:
    # Resolve in parallel: a cold registry lookup is several seconds per image.
    with ThreadPoolExecutor(max_workers=len(PRESETS)) as pool:
        return list(pool.map(_resolve_preset, PRESETS))
