from fastapi import APIRouter, Depends, Response
from sqlmodel import Session

from app.config import get_settings
from app.db import get_session
from app.deps import require_panel_role
from app.errors import api_error
from app.services import client_compose
from app.services.auth import Identity

router = APIRouter(tags=["client"])


@router.get("/client/compose")
def download_client_compose(
    session: Session = Depends(get_session),
    identity: Identity = Depends(require_panel_role("viewer")),
) -> Response:
    try:
        content = client_compose.render(session, identity, get_settings())
    except client_compose.ClientComposeError as exc:
        raise api_error(exc.status_code, exc.code, exc.message, **exc.extra) from exc
    return Response(
        content=content,
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="docker-compose.yml"'},
    )
