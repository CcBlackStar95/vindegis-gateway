"""Per-client fixed-window rate limiting for the /api surface.

The limiter is in-process: counts are not shared between uvicorn workers or
replicas, so with N workers a client can make up to N times the configured
number of requests per window. Keep one worker (the current deployment) until a
shared store is added.
"""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from fastapi import Request
from starlette.responses import JSONResponse

from app.config import get_settings

RATE_LIMITED = {
    "detail": {
        "code": "rate_limited",
        "message": "too many requests",
    }
}

EXEMPT_PATHS = frozenset({"/api/health"})

MAX_KEYS = 10_000

MAX_KEY_LENGTH = 64


@dataclass
class _Bucket:
    count: int
    window_start: float


class FixedWindowLimiter:
    """Thread-safe fixed-window counter with one bucket per client key."""

    def __init__(self, clock: Callable[[], float] | None = None, max_keys: int = MAX_KEYS) -> None:
        self._clock = clock or time.monotonic
        self._max_keys = max(1, max_keys)
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def hit(self, key: str, limit: int, window_seconds: float) -> tuple[bool, float]:
        """Count one request for key.

        Returns ``(allowed, retry_after_seconds)``; the delay is zero when the
        request is allowed and the remaining window otherwise.
        """

        limit = max(1, int(limit))
        window = max(1.0, float(window_seconds))
        with self._lock:
            now = self._clock()
            bucket = self._buckets.get(key)
            if bucket is not None and now - bucket.window_start < window:
                self._buckets.move_to_end(key)
            else:
                if bucket is None:
                    self._evict(now, window)
                bucket = _Bucket(count=0, window_start=now)
                self._buckets[key] = bucket
                self._buckets.move_to_end(key)
            bucket.count += 1
            if bucket.count > limit:
                return False, max(0.0, window - (now - bucket.window_start))
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def _evict(self, now: float, window: float) -> None:
        """Make room for one new key by dropping expired or oldest buckets."""

        while len(self._buckets) >= self._max_keys:
            _, bucket = next(iter(self._buckets.items()))
            self._buckets.popitem(last=False)
            if now - bucket.window_start < window:
                break


limiter = FixedWindowLimiter()


def reset_rate_limiter() -> None:
    """Clear every bucket; used by tests and after a configuration change."""

    limiter.reset()


def client_key(request: Request) -> str:
    """Identify the caller: canonical X-Real-IP, client.host, else unknown."""

    real_ip = request.headers.get("x-real-ip")
    if real_ip is not None:
        candidate = real_ip.strip()
        if candidate and len(candidate) <= MAX_KEY_LENGTH:
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def is_limited_path(path: str) -> bool:
    if path in EXEMPT_PATHS:
        return False
    return path == "/api" or path.startswith("/api/")


async def rate_limit(request: Request, call_next):
    settings = get_settings()
    if not settings.rate_limit_enabled or not is_limited_path(request.url.path):
        return await call_next(request)

    allowed, retry_after = limiter.hit(
        client_key(request),
        settings.rate_limit_requests,
        settings.rate_limit_window_seconds,
    )
    if not allowed:
        headers = {"Retry-After": str(max(1, math.ceil(retry_after)))}
        return JSONResponse(status_code=429, content=RATE_LIMITED, headers=headers)
    return await call_next(request)
