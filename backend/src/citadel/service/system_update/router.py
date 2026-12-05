# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.config import get_current_version, settings
from citadel.fw.auth.service import get_current_user
from citadel.fw.model import get_session, ts_now
from .checker import (
    check_latest_release,
    check_rate_limit,
    is_chart_version_available,
)
from .model import SystemUpdateConfig, SystemUpdateRecord
from .semver import VALID_CHANNELS, parse_semver
from .upgrader import (
    get_deployment_mode,
    get_upgrade_job_logs,
    launch_helm_upgrade_job,
    reconcile_running_upgrades,
)

router = APIRouter(prefix="/system/updates", tags=["system-updates"])


class UpdateSettingsRequest(BaseModel):
    channel: str

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        if value not in VALID_CHANNELS:
            raise ValueError(
                f"Invalid release channel '{value}'. Must be one of: {', '.join(VALID_CHANNELS)}"
            )
        return value


class TriggerUpgradeRequest(BaseModel):
    target_version: str

    @field_validator("target_version")
    @classmethod
    def validate_version(cls, value: str) -> str:
        sv = parse_semver(value)
        return sv.raw


async def _require_superadmin(request: Request, session: AsyncSession) -> str:
    """Ensure the caller is a superadmin when auth is enabled; return actor identifier."""
    if not settings.enable_auth:
        return "system"
    user = await get_current_user(request, session)
    if not getattr(user, "is_superadmin", False):
        raise HTTPException(
            status_code=403,
            detail="Only superadmins can manage system updates.",
        )
    return user.name or user.email or str(user.id)


async def _get_or_create_config(session: AsyncSession) -> SystemUpdateConfig:
    """Fetch the singleton SystemUpdateConfig row or initialize it with defaults."""
    stmt = select(SystemUpdateConfig).order_by(SystemUpdateConfig.id.asc()).limit(1)
    cfg = (await session.exec(stmt)).first()
    if cfg is None:
        cfg = SystemUpdateConfig(
            channel=settings.update_channel
            if settings.update_channel in VALID_CHANNELS
            else "stable",
            check_interval_seconds=settings.update_check_interval_seconds,
        )
        session.add(cfg)
        await session.flush()
        await session.refresh(cfg)
    return cfg


def _serialize_record(record: SystemUpdateRecord) -> dict:
    return {
        "id": record.id,
        "from_version": record.from_version,
        "target_version": record.target_version,
        "status": record.status,
        "job_name": record.job_name,
        "namespace": record.namespace,
        "triggered_by": record.triggered_by,
        "message": record.message,
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "completed_at": (
            record.completed_at.isoformat() if record.completed_at else None
        ),
    }


@router.get("/status")
async def get_system_update_status(
    session: AsyncSession = Depends(get_session),
):
    """Return current version, cached online release status, config, and upgrade history."""
    cfg = await _get_or_create_config(session)
    await reconcile_running_upgrades(session)

    current_version = get_current_version()
    check_result = await check_latest_release(
        current_version=current_version,
        channel=cfg.channel,
        force=False,
    )

    records_stmt = (
        select(SystemUpdateRecord)
        .order_by(SystemUpdateRecord.started_at.desc())
        .limit(20)
    )
    records = (await session.exec(records_stmt)).all()

    return {
        "data": {
            "current_version": current_version,
            "chart_version": settings.chart_version,
            "deployment_mode": get_deployment_mode(),
            "helm_release_name": settings.helm_release_name,
            "helm_namespace": settings.helm_namespace,
            "chart_oci": settings.update_chart_oci,
            "check_status": check_result["check_status"],
            "update_available": check_result["update_available"],
            "latest_release": check_result["latest_release"],
            "available_releases": check_result.get("available_releases", []),
            "checked_at": check_result.get("checked_at"),
            "error": check_result.get("error"),
            "config": {
                "channel": cfg.channel,
                "update_check_enabled": settings.update_check_enabled,
                "auto_update_enabled": False,
            },
            "recent_upgrades": [_serialize_record(r) for r in records],
        }
    }


@router.post("/_check")
async def trigger_update_check(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Force an immediate release check (superadmin only, rate-limited)."""
    await _require_superadmin(request, session)
    if not settings.update_check_enabled:
        return {
            "data": {
                "check_status": "disabled",
                "update_available": False,
                "latest_release": None,
                "available_releases": [],
                "checked_at": None,
                "error": None,
            }
        }

    allowed = await check_rate_limit()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Please wait 60 seconds between manual update checks.",
        )

    cfg = await _get_or_create_config(session)
    result = await check_latest_release(
        current_version=get_current_version(),
        channel=cfg.channel,
        force=True,
    )
    return {"data": result}


@router.put("/settings")
async def update_system_update_settings(
    payload: UpdateSettingsRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Update release channel preference (superadmin only)."""
    await _require_superadmin(request, session)
    cfg = await _get_or_create_config(session)
    cfg.channel = payload.channel
    cfg.modified = ts_now()
    session.add(cfg)
    await session.flush()
    await session.refresh(cfg)

    check_result = await check_latest_release(
        current_version=get_current_version(),
        channel=cfg.channel,
        force=False,
    )
    return {
        "data": {
            "channel": cfg.channel,
            "update_check_enabled": settings.update_check_enabled,
            "auto_update_enabled": False,
            "check_status": check_result["check_status"],
            "update_available": check_result["update_available"],
            "latest_release": check_result["latest_release"],
            "available_releases": check_result.get("available_releases", []),
            "checked_at": check_result.get("checked_at"),
            "error": check_result.get("error"),
        }
    }


@router.post("/_upgrade")
async def trigger_manual_upgrade(
    payload: TriggerUpgradeRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Trigger a manual detached Helm upgrade Job for target_version (superadmin only)."""
    username = await _require_superadmin(request, session)

    if get_deployment_mode() != "helm":
        raise HTTPException(
            status_code=400,
            detail="In-cluster upgrade is only available when deployed via Helm on Kubernetes.",
        )

    if settings.update_check_enabled:
        available = await is_chart_version_available(payload.target_version)
        if not available:
            raise HTTPException(
                status_code=400,
                detail=f"Helm chart version {payload.target_version} is not yet available in {settings.update_chart_oci}.",
            )

    record = await launch_helm_upgrade_job(
        session,
        target_version=payload.target_version,
        triggered_by=f"manual:{username}",
    )
    return {"data": _serialize_record(record)}


@router.get("/jobs/{job_name}/logs")
async def read_upgrade_job_logs(
    job_name: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Return pod logs for a detached Helm upgrade Job (superadmin only)."""
    await _require_superadmin(request, session)
    logs = get_upgrade_job_logs(job_name)
    return {"data": {"job_name": job_name, "logs": logs}}
