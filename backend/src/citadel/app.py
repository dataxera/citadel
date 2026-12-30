# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import fastapi
from pathlib import Path
from .config import settings, logger, validate_required_secrets

from .service.s3_storage import router as s3_router
from .service.ldap_config import router as ldap_config_router
from .service.smtp_config import router as smtp_config_router
from .service.project import router as project_router
from .service.k8s_cluster import (
    router as k8s_cluster_router,
    ws_router as k8s_cluster_ws_router,
)
from .service.project_user import router as project_user_router
from .service.user import router as user_router
from .datasource_service import (
    db_router,
)
from .fw.auth import (
    router as auth_router,
    verify_token,
    User,
)
from .platform_service.pgsql import router as pgsql_router
from .platform_service.hive_metastore import router as hms_router
from .platform_service.trino import router as trino_router
from .platform_service.superset import router as superset_router
from .platform_service.airflow import router as airflow_router
from .platform_service.kafka import router as kafka_router
from .platform_service.nifi import router as nifi_router
from .platform_service.doris import router as doris_router
from .platform_service.doris_disaggregated import router as doris_disaggregated_router
from .platform_service.foundationdb import router as foundationdb_router
from .platform_service.custom_app import router as custom_app_router
from .backup_service.pgsql.views import router as pgsql_backup_router
from .backup_service.doris.views import router as doris_backup_router
from .backup_service.nifi.views import router as nifi_backup_router
from .service.name_tracker import router as name_tracker_router
from .service.dependency_tracker import router as dependency_tracker_router
from .service.ssh_key import router as ssh_key_router
from .service.git_repo import router as git_repo_router
from .service.container_registry import router as container_registry_router
from .service.stack import router as stack_router
from .service.trusted_certs import router as trusted_certs_router
from .service.fleet import fleet_router
from .service.data_platform import router as data_platform_router
from .service.system_update import router as system_update_router
from .service.system_license import router as system_license_router
from .service.api_key.views import router as api_key_router
from .service.system_license.views import get_effective_edition, get_or_create_installation_id
from .mcp import mcp_asgi_app, mcp_server
from .fw.model import AsyncSession as CitadelAsyncSession, get_engine


import asyncio
from .crypto import _get_fernet_instance
from .tasks.name_tracker import scan_and_clean_names
from .tasks.k8s_cluster_status import recover_stuck_sync_tasks
from .tasks.data_platform_tasks import recover_stuck_data_platform_deploy_tasks
from .tasks.pgsql_dr_tasks import recover_stuck_pgsql_dr_tasks
from .tasks.kafka_dr_tasks import recover_stuck_kafka_dr_tasks
from .tasks.foundationdb_dr_tasks import recover_stuck_foundationdb_dr_tasks
from .tasks.doris_backup_tasks import recover_stuck_doris_restore_tasks
from .tasks.tracker import router as background_task_runs_router
from .service.db_metadata.views import router as db_metadata_router
from .fw.model import AsyncSession
from sqlmodel import select

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError, HTTPException
from fastapi import Depends
from fastapi.security import HTTPBearer
from starlette.requests import HTTPConnection
from .fw.service import Error, ValidationErrorDetail
from .fw.exc import CitadelError

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: fastapi.FastAPI):
    _get_fernet_instance()
    validate_required_secrets()

    try:
        async with CitadelAsyncSession(get_engine()) as session:
            await get_or_create_installation_id(session)
    except Exception as e:
        logger.warning(f"Failed to initialize installation identity on startup: {e}")

    asyncio.create_task(scan_and_clean_names())
    try:
        recover_stuck_sync_tasks.delay(stale_seconds=0)
        recover_stuck_data_platform_deploy_tasks.delay(stale_seconds=0)
        recover_stuck_pgsql_dr_tasks.delay(stale_seconds=0)
        recover_stuck_kafka_dr_tasks.delay(stale_seconds=0)
        recover_stuck_foundationdb_dr_tasks.delay(stale_seconds=0)
        recover_stuck_doris_restore_tasks.delay(stale_seconds=0)
    except Exception as e:
        logger.warning(f"Failed to enqueue startup sync recovery task: {e}")
    mcp_asgi_app.reset_app()
    async with mcp_server.session_manager.run():
        yield


class OptionalHTTPBearer(HTTPBearer):
    """HTTPBearer security dependency that skips WebSocket scopes while keeping OpenAPI metadata."""

    async def __call__(self, request: HTTPConnection):
        """Return bearer credentials for HTTP requests and None for WebSocket connections."""
        if request.scope.get("type") == "websocket":
            return None
        return await super().__call__(request)


app = fastapi.FastAPI(
    title="Citadel",
    lifespan=lifespan,
    dependencies=[
        Depends(verify_token),
        Depends(OptionalHTTPBearer(auto_error=False)),
    ],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: fastapi.Request, exc: RequestValidationError
):
    # For validation errors, we might have multiple, but the spec says single ValidationErrorDetail.
    # We take the first one as representative if there are multiple.
    errors = exc.errors()
    if not errors:
        detail = "Validation failed"
    else:
        detail = [
            ValidationErrorDetail(
                msg=err.get("msg", "Value error"),
                type=err.get("type", "value_error"),
                loc=[str(l) for l in err.get("loc", [])],
            )
            for err in errors
        ]

    error_resp = Error(status="error", type="validation_error", detail=detail)
    return JSONResponse(status_code=422, content=error_resp.model_dump())


@app.exception_handler(HTTPException)
async def http_exception_handler(request: fastapi.Request, exc: HTTPException):
    # Handle standard HTTP exceptions
    if exc.status_code >= 500:
        logger.exception("An unexpected server error occurred:")
    # If exc.detail is a list (like from some of our custom exceptions), inspect the first item
    detail_msg = exc.detail
    if isinstance(detail_msg, list) and len(detail_msg) > 0:
        # Check if it's a list of validation errors
        if all(isinstance(d, dict) and "msg" in d for d in detail_msg):
            detail = [
                ValidationErrorDetail(
                    msg=d.get("msg", ""),
                    type=d.get("type", "value_error"),
                    loc=[str(l) for l in d.get("loc", [])],
                )
                for d in detail_msg
            ]
            error_resp = Error(status="error", type="validation_error", detail=detail)
            return JSONResponse(
                status_code=exc.status_code, content=error_resp.model_dump()
            )
        else:
            detail_msg = str(detail_msg[0])
    elif isinstance(detail_msg, list):
        detail_msg = "An error occurred"

    error_resp = Error(status="error", type="http_error", detail=str(detail_msg))
    return JSONResponse(status_code=exc.status_code, content=error_resp.model_dump())


@app.exception_handler(CitadelError)
async def citadel_exception_handler(request: fastapi.Request, exc: CitadelError):
    # CitadelError inherits from HTTPException, but we handle it specifically if needed.
    # Reuse http_exception_handler logic for now as they are very similar.
    return await http_exception_handler(request, exc)


@app.exception_handler(Exception)
async def general_exception_handler(request: fastapi.Request, exc: Exception):
    # Handle any other unexpected exceptions
    logger.exception("An unexpected error occurred:")
    error_resp = Error(status="error", type="server_error", detail=str(exc))
    return JSONResponse(status_code=500, content=error_resp.model_dump())


@app.exception_handler(404)
async def not_found_handler(request: fastapi.Request, exc: Exception):
    # This handles both non-existent routes and raised 404s.
    # If it's a raised HTTPException, use its detail.
    detail = "Not Found"
    if isinstance(exc, HTTPException):
        detail = exc.detail
        if isinstance(detail, list) and len(detail) > 0:
            if isinstance(detail[0], dict) and "msg" in detail[0]:
                detail = detail[0]["msg"]
            else:
                detail = str(detail[0])

    error_resp = Error(status="error", type="http_error", detail=str(detail))
    return JSONResponse(status_code=404, content=error_resp.model_dump())


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/feature-flags")
async def feature_flags(session: AsyncSession):
    """Return application feature flags and initial setup status."""
    result = await session.exec(select(User.id).limit(1))
    has_users = result.first() is not None
    edition = await get_effective_edition(session)
    return {
        "oidc_enabled": settings.oidc_issuer is not None,
        "enable_dex": settings.enable_dex,
        "has_users": has_users,
        "edition": edition,
        "enable_doris_disaggregated": settings.enable_doris_disaggregated,
    }


@app.get("/api/v1/_brand")
async def get_brand():
    """
    Get brand name and logo SVG content.
    """
    assets_dir = Path(__file__).parent / "resources" / "assets"
    logo_filename = settings.brand_logo or "logo.svg"
    logo_path = assets_dir / logo_filename

    logo_content = ""
    try:
        if logo_path.exists():
            logo_content = logo_path.read_text(encoding="utf-8")
        else:
            fallback_path = assets_dir / "logo.svg"
            if fallback_path.exists():
                logo_content = fallback_path.read_text(encoding="utf-8")
    except Exception as e:
        logger.error(f"Error reading brand logo: {e}")

    return {
        "name": settings.brand_name,
        "logo": logo_content,
        "bgcolor": settings.brand_bgcolor,
    }





app.include_router(project_router, prefix="/api/v1")
app.include_router(k8s_cluster_router, prefix="/api/v1")
app.include_router(k8s_cluster_ws_router, prefix="/api/v1")
app.include_router(project_user_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(user_router, prefix="/api/v1")
app.include_router(pgsql_router, prefix="/api/v1")
app.include_router(hms_router, prefix="/api/v1")
app.include_router(trino_router, prefix="/api/v1")
app.include_router(superset_router, prefix="/api/v1")
app.include_router(airflow_router, prefix="/api/v1")
app.include_router(kafka_router, prefix="/api/v1")
app.include_router(nifi_router, prefix="/api/v1")
app.include_router(doris_router, prefix="/api/v1")
app.include_router(doris_disaggregated_router, prefix="/api/v1")
app.include_router(foundationdb_router, prefix="/api/v1")
app.include_router(custom_app_router, prefix="/api/v1")
app.include_router(pgsql_backup_router, prefix="/api/v1")
app.include_router(doris_backup_router, prefix="/api/v1")
app.include_router(nifi_backup_router, prefix="/api/v1")
app.include_router(s3_router, prefix="/api/v1")
app.include_router(ldap_config_router, prefix="/api/v1")
app.include_router(smtp_config_router, prefix="/api/v1")
app.include_router(name_tracker_router, prefix="/api/v1")
app.include_router(dependency_tracker_router, prefix="/api/v1")
app.include_router(ssh_key_router, prefix="/api/v1")
app.include_router(git_repo_router, prefix="/api/v1")
app.include_router(container_registry_router, prefix="/api/v1")
app.include_router(stack_router, prefix="/api/v1")
app.include_router(trusted_certs_router, prefix="/api/v1")
app.include_router(fleet_router, prefix="/api/v1")
app.include_router(data_platform_router, prefix="/api/v1")
app.include_router(system_update_router, prefix="/api/v1")
app.include_router(system_license_router, prefix="/api/v1")
app.include_router(api_key_router, prefix="/api/v1")
app.include_router(background_task_runs_router, prefix="/api/v1")
app.include_router(db_metadata_router, prefix="/api/v1")


app.include_router(db_router, prefix="/api/v1/database-sources")
app.mount("/api/v1/mcp", mcp_asgi_app)
