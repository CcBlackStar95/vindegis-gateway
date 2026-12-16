from fastapi import APIRouter, Depends

from app.config import get_settings
from app.models.api import ConfigOut, IdentityOut
from app.services.auth import Identity, get_current_identity

router = APIRouter(tags=["auth"])


@router.get("/config", response_model=ConfigOut)
def config(_: Identity = Depends(get_current_identity)) -> ConfigOut:
    settings = get_settings()
    return ConfigOut(
        public_gateway_url=settings.resolved_public_gateway_url,
        base_path=settings.base_path,
    )


@router.get("/me", response_model=IdentityOut)
def me(identity: Identity = Depends(get_current_identity)) -> IdentityOut:
    return IdentityOut(
        sub=identity.sub,
        username=identity.username,
        email=identity.email,
        name=identity.name,
        roles=identity.role_list,
        dev=identity.dev,
    )
