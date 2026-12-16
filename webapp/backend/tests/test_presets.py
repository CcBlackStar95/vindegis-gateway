from app.services import presets


def test_presets_are_single_definitions_with_docker_images(monkeypatch):
    monkeypatch.setattr(
        presets, "_docker_available",
        lambda image: image.startswith("mongo:8.0") or image.startswith("redis:7.4"),
    )
    presets._resolve.cache_clear()
    catalog = {item["id"]: item for item in presets.list_presets()}
    assert set(catalog) == {"minio", "mongodb", "redis", "elasticsearch"}
    assert catalog["mongodb"]["image"] == "mongo:8.0"
    assert catalog["mongodb"]["image_source"] == "docker"
    assert catalog["redis"]["image"] == "redis:7.4"
    assert catalog["minio"]["image_source"] == "fallback"
    assert catalog["minio"]["command"] is None
    minio = {item["name"]: item for item in catalog["minio"]["endpoints"]}
    assert set(minio) == {"default", "presigned", "service", "console"}
    assert minio["default"]["kind"] == "s3"
    assert minio["default"]["prefix"] == "/{slug}/assets"
    assert minio["default"]["s3"]["bucket"] == "assets"
    assert minio["default"]["tunnel_enabled"] is False
    assert minio["default"]["s3"]["virtual_host"] is False
    assert minio["default"]["s3"].get("presigned", False) is False
    assert minio["presigned"]["kind"] == "s3"
    assert minio["presigned"]["prefix"] == "/{slug}/data"
    assert minio["presigned"]["s3"]["bucket"] == "assets"
    assert minio["presigned"]["s3"]["presigned"] is True
    assert minio["presigned"]["s3"]["presigned_passthrough"] is True
    assert minio["service"]["kind"] == "tcp"
    assert minio["service"]["tunnel_enabled"] is True
    for item in catalog.values():
        assert item["endpoints"]
        assert all("managed" not in endpoint for endpoint in item["endpoints"])


def test_presets_fall_back_to_the_lts_candidate(monkeypatch):
    monkeypatch.setattr(presets, "_docker_available", lambda image: False)
    presets._resolve.cache_clear()
    catalog = {item["id"]: item for item in presets.list_presets()}
    assert catalog["mongodb"]["image"] == "mongo:8.0"
    assert catalog["redis"]["image"] == "redis:7.4"
    assert catalog["mongodb"]["image_source"] == "fallback"
    assert catalog["minio"]["image"] == "bitnamilegacy/minio:latest"
