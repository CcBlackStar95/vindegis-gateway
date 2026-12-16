import logging
import os
import subprocess
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.api import (
    audit,
    auth,
    client,
    deploy,
    gateway,
    health,
    presets,
    groups,
    services,
    settings as settings_api,
    users,
)
from app.config import Settings, get_settings
from app.db import init_db
from app.middleware import body_size_limit
from app.rate_limit import rate_limit
from app.services import tunnel as tunnel_service
from app.services.auth import auth_configured
from app.services.secrets import SecretsError, validate_secret_key

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def _check_docker_access(settings: Settings) -> None:
    """Fail startup when the panel cannot reach Docker.

    A wrong DOCKER_SOCKET_GID otherwise leaves a container that reports
    healthy while route apply, service deploy and tunnel management all fail
    with permission denied.
    """
    if not os.path.exists(settings.docker_socket_path):
        raise RuntimeError(
            f"Docker socket {settings.docker_socket_path} is not mounted; the "
            "panel needs it to manage routes and services"
        )
    try:
        result = subprocess.run(
            [settings.docker_binary, "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            "cannot run the Docker CLI; the panel needs it for route reload and "
            f"managed services: {exc}"
        ) from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise RuntimeError(
            "cannot access the Docker socket; set DOCKER_SOCKET_GID to the host "
            "socket group (stat -c %g /var/run/docker.sock): "
            + (detail[-1] if detail else "permission denied")
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    log = logging.getLogger("webapp")
    log.info("%s starting in %s", settings.app_name, settings.environment)
    if settings.dev:
        log.warning("WEBAPP_DEV=true: authentication is bypassed for a local admin session")
    else:
        if not settings.secret_key:
            raise RuntimeError("WEBAPP_SECRET_KEY must be set outside development")
        validate_secret_key(settings.secret_key)
        if not auth_configured(settings):
            log.error("Keycloak is not configured: authenticated endpoints will refuse requests")
    if settings.docker_required:
        _check_docker_access(settings)
    await run_in_threadpool(init_db)
    await run_in_threadpool(tunnel_service.sync_from_engine)
    yield
    log.info("%s stopping", settings.app_name)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Vindegis Console",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(presets.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(audit.router, prefix="/api")
    app.include_router(services.router, prefix="/api")
    app.include_router(deploy.router, prefix="/api")
    app.include_router(gateway.router, prefix="/api")
    app.include_router(client.router, prefix="/api")
    app.include_router(groups.router, prefix="/api")
    app.include_router(users.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")

    @app.middleware("http")
    async def body_size_limit_middleware(request: Request, call_next):
        return await body_size_limit(request, call_next)

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):
        return await rate_limit(request, call_next)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.url.path == "/api" or request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(SecretsError)
    async def secret_key_mismatch(_: Request, exc: SecretsError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "code": "secret_key_mismatch",
                    "message": str(exc),
                }
            },
        )

    return app


app = create_app()
