from app.config import get_settings
from app.rate_limit import FixedWindowLimiter, RATE_LIMITED, reset_rate_limiter
from app.rate_limit import limiter as global_limiter

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_up_to_limit_and_rejects_the_next_request():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock)

    for _ in range(3):
        assert limiter.hit("client-a", limit=3, window_seconds=10) == (True, 0.0)

    allowed, retry_after = limiter.hit("client-a", limit=3, window_seconds=10)
    assert allowed is False
    assert retry_after == 10.0


def test_retry_delay_counts_down_within_the_window():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock)
    for _ in range(2):
        limiter.hit("client-a", limit=2, window_seconds=10)

    clock.advance(4)
    allowed, retry_after = limiter.hit("client-a", limit=2, window_seconds=10)
    assert allowed is False
    assert retry_after == 6.0


def test_window_resets_after_the_configured_duration():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock)
    for _ in range(2):
        limiter.hit("client-a", limit=2, window_seconds=10)
    assert limiter.hit("client-a", limit=2, window_seconds=10)[0] is False

    clock.advance(10)
    assert limiter.hit("client-a", limit=2, window_seconds=10) == (True, 0.0)


def test_buckets_are_per_client_key():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock)
    for _ in range(2):
        limiter.hit("client-a", limit=2, window_seconds=10)

    assert limiter.hit("client-a", limit=2, window_seconds=10)[0] is False
    assert limiter.hit("client-b", limit=2, window_seconds=10) == (True, 0.0)


def test_reset_helper_clears_all_buckets():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock)
    for _ in range(2):
        limiter.hit("client-a", limit=2, window_seconds=10)
    assert limiter.hit("client-a", limit=2, window_seconds=10)[0] is False

    limiter.reset()
    assert limiter.hit("client-a", limit=2, window_seconds=10) == (True, 0.0)


def test_integration_limit_returns_429_with_headers_and_health_is_exempt(
    client, auth_headers, monkeypatch
):
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        viewer = auth_headers(("vindegis-viewer",))
        for _ in range(2):
            assert client.get("/api/services", headers=viewer).status_code == 200

        limited = client.get("/api/services", headers=viewer)
        assert limited.status_code == 429
        assert limited.json() == RATE_LIMITED
        assert limited.json()["detail"]["code"] == "rate_limited"
        assert int(limited.headers["retry-after"]) >= 1
        for name, value in SECURITY_HEADERS.items():
            assert limited.headers[name] == value
        assert limited.headers["cache-control"] == "no-store"

        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 200

        reset_rate_limiter()
        assert client.get("/api/services", headers=viewer).status_code == 200
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_integration_x_real_ip_selects_the_bucket(client, auth_headers, monkeypatch):
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        viewer = auth_headers(("vindegis-viewer",))
        first = client.get("/api/services", headers={**viewer, "X-Real-IP": "203.0.113.7"})
        assert first.status_code == 200
        second = client.get("/api/services", headers={**viewer, "X-Real-IP": "203.0.113.7"})
        assert second.status_code == 429

        other = client.get("/api/services", headers={**viewer, "X-Real-IP": "203.0.113.8"})
        assert other.status_code == 200
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_evicts_least_recently_used_key_when_full():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock, max_keys=2)

    assert limiter.hit("a", limit=1, window_seconds=60) == (True, 0.0)
    assert limiter.hit("b", limit=1, window_seconds=60) == (True, 0.0)
    assert limiter.hit("a", limit=1, window_seconds=60)[0] is False

    assert limiter.hit("c", limit=1, window_seconds=60) == (True, 0.0)

    assert "b" not in limiter._buckets
    assert "a" in limiter._buckets
    assert "c" in limiter._buckets
    assert len(limiter._buckets) == 2


def test_integration_equivalent_ipv6_spellings_share_a_bucket(
    client, auth_headers, monkeypatch
):
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        viewer = auth_headers(("vindegis-viewer",))
        first = client.get("/api/services", headers={**viewer, "X-Real-IP": "2001:0db8::1"})
        assert first.status_code == 200
        second = client.get("/api/services", headers={**viewer, "X-Real-IP": "2001:db8::1"})
        assert second.status_code == 429
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_integration_invalid_headers_fall_back_to_peer_bucket(
    client, auth_headers, monkeypatch
):
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        viewer = auth_headers(("vindegis-viewer",))
        first = client.get("/api/services", headers={**viewer, "X-Real-IP": "not-an-ip"})
        assert first.status_code == 200
        second = client.get(
            "/api/services", headers={**viewer, "X-Real-IP": "still-not-an-ip"}
        )
        assert second.status_code == 429
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_evicts_expired_oldest_bucket_before_active_key():
    clock = FakeClock()
    limiter = FixedWindowLimiter(clock=clock, max_keys=2)

    assert limiter.hit("old", limit=1, window_seconds=10) == (True, 0.0)
    clock.advance(10)
    assert limiter.hit("new", limit=1, window_seconds=10) == (True, 0.0)

    assert limiter.hit("third", limit=1, window_seconds=10) == (True, 0.0)

    assert "old" not in limiter._buckets
    assert "new" in limiter._buckets
    assert "third" in limiter._buckets
    assert len(limiter._buckets) == 2


def test_integration_disabled_limit_never_rejects(client, auth_headers, monkeypatch):
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("WEBAPP_RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()
    reset_rate_limiter()
    try:
        viewer = auth_headers(("vindegis-viewer",))
        for _ in range(3):
            assert client.get("/api/services", headers=viewer).status_code == 200
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_global_limiter_is_shared_and_resettable():
    reset_rate_limiter()
    assert global_limiter.hit("shared", limit=1, window_seconds=60) == (True, 0.0)
    reset_rate_limiter()
    assert global_limiter.hit("shared", limit=1, window_seconds=60) == (True, 0.0)
