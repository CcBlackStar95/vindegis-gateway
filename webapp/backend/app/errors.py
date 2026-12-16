from typing import Any

from fastapi import HTTPException


def api_error(
    status_code: int,
    code: str,
    message: str | None = None,
    headers: dict[str, str] | None = None,
    **extra: Any,
) -> HTTPException:
    """Problem-style error: a stable code first, optional context after it."""
    detail: dict[str, Any] = {"code": code, "message": message or code}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail, headers=headers)
