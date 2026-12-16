from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.db import get_session
from app.deps import require_panel_role
from app.models.api import AuditPage
from app.services import audit as audit_service

router = APIRouter(tags=["audit"])


@router.get("/audit", response_model=AuditPage)
def list_audit(
    service: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: Literal["ok", "error"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
    _: object = Depends(require_panel_role("viewer")),
) -> AuditPage:
    rows, total = audit_service.list_entries(
        session,
        service=service,
        actor=actor,
        action=action,
        result=result,
        limit=limit,
        offset=offset,
    )
    return AuditPage(
        items=[audit_service.to_out(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
