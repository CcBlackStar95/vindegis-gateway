from fastapi import Request
from starlette.responses import JSONResponse

from app.config import get_settings

MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH"})

PAYLOAD_TOO_LARGE = {
    "detail": {
        "code": "payload_too_large",
        "message": "request body exceeds the configured limit",
    }
}


def declared_length(request: Request) -> int | None:
    """Return a usable Content-Length, or None when absent or invalid.

    A missing or malformed Content-Length is allowed through: nginx enforces
    chunked bodies with client_max_body_size, and the request is left to the
    normal validation path.
    """

    raw = request.headers.get("content-length")
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


async def body_size_limit(request: Request, call_next):
    if request.method in MUTATING_METHODS:
        length = declared_length(request)
        limit = get_settings().max_body_bytes
        if length is not None and length > limit:
            return JSONResponse(status_code=413, content=PAYLOAD_TOO_LARGE)
    return await call_next(request)
