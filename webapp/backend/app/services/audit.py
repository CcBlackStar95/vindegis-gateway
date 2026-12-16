import json
import re
from typing import Any

from sqlalchemy import func, or_
from sqlmodel import Session, select

from app.models.api import AuditOut
from app.models.db import Audit, utcnow

SECRET_KEY = re.compile(
    r"(secret|password|passwd|token|authorization|cookie|credential|private|api[_-]?key|access[_-]?key)",
    re.IGNORECASE,
)
REDACTED = "***"
MAX_TEXT = 2000
MAX_SUMMARY = 16000
MAX_ITEMS = 100


def _text(value: str, limit: int = MAX_TEXT) -> str:
    return value if len(value) <= limit else value[:limit] + "..."


def _scrub(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return REDACTED
    if isinstance(value, dict):
        cleaned = {}
        for key, item in list(value.items())[:MAX_ITEMS]:
            name = str(key)
            cleaned[name] = REDACTED if SECRET_KEY.search(name) else _scrub(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_scrub(item, depth + 1) for item in list(value)[:MAX_ITEMS]]
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _text(str(value))


def record(
    session: Session,
    *,
    actor_sub: str,
    actor_email: str | None = None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    summary: dict[str, Any] | None = None,
    result: str = "ok",
    error: str | None = None,
) -> Audit:
    if result not in ("ok", "error"):
        raise ValueError("audit result must be 'ok' or 'error'")
    payload = json.dumps(_scrub(summary or {}), sort_keys=True, separators=(",", ":"), default=str)
    entry = Audit(
        actor_sub=actor_sub,
        actor_email=actor_email,
        action=action,
        target_type=target_type,
        target_id=target_id,
        summary=_text(payload, MAX_SUMMARY),
        result=result,
        error=_text(error) if error else None,
        created_at=utcnow(),
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def _filters(
    *,
    service: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
):
    conditions = []
    if service:
        conditions.append(Audit.target_type == "service")
        conditions.append(Audit.target_id == service)
    if actor:
        conditions.append(or_(Audit.actor_sub == actor, Audit.actor_email == actor))
    if action:
        conditions.append(Audit.action == action)
    if result:
        conditions.append(Audit.result == result)
    return conditions


def list_entries(
    session: Session,
    *,
    service: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[Audit], int]:
    conditions = _filters(service=service, actor=actor, action=action, result=result)
    query = select(Audit)
    count_query = select(func.count()).select_from(Audit)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)

    total = int(session.scalar(count_query) or 0)
    rows = list(
        session.exec(
            query.order_by(Audit.created_at.desc(), Audit.id.desc()).offset(offset).limit(limit)
        ).all()
    )
    return rows, total


def to_out(entry: Audit) -> AuditOut:
    try:
        summary = json.loads(entry.summary or "{}")
    except json.JSONDecodeError:
        summary = {}
    return AuditOut(
        id=entry.id or 0,
        actor_sub=entry.actor_sub,
        actor_email=entry.actor_email,
        action=entry.action,
        target_type=entry.target_type,
        target_id=entry.target_id,
        summary=summary if isinstance(summary, dict) else {},
        result=entry.result if entry.result in ("ok", "error") else "error",
        error=entry.error,
        created_at=entry.created_at,
    )
