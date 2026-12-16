from fastapi import APIRouter, Depends

from app.deps import require_panel_role
from app.models.api import PresetOut
from app.services import presets as preset_service

router = APIRouter(tags=["presets"])


@router.get("/presets", response_model=list[PresetOut])
def list_presets(
    _: object = Depends(require_panel_role("viewer")),
) -> list[dict]:
    return preset_service.list_presets()
