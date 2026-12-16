from fastapi import APIRouter

from app.config import get_settings
from app.db import check_database
from app.models.api import ComponentHealth, HealthOut

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    settings = get_settings()
    database_ok, database_detail = check_database()
    database = ComponentHealth(
        status="ok" if database_ok else "error",
        detail=database_detail,
    )
    gateway = ComponentHealth(status="unknown", detail=None)
    return HealthOut(
        status="ok" if database_ok else "degraded",
        service="webapp-backend",
        version="0.1.0",
        environment=settings.environment,
        database=database,
        gateway=gateway,
    )
