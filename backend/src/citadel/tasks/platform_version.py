# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import timedelta
from sqlalchemy import func
from sqlmodel import delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.celery_app import app
from citadel.config import logger, settings
from citadel.fw.model import get_engine, ts_now
from citadel.platform_service.version import PlatformVersion
from .base import run_async


async def prune_expired_platform_versions() -> int:
    """Prune PlatformVersion rows older than retention days, always keeping the latest version per instance."""
    retention_days = getattr(settings, "platform_version_retention_days", 365)
    if retention_days <= 0:
        return 0

    cutoff = ts_now() - timedelta(days=retention_days)
    engine = get_engine()
    deleted_total = 0

    async with AsyncSession(engine) as session:
        # Find latest version per (service_type, platform_id) for instances with expired rows
        latest_stmt = (
            select(
                PlatformVersion.service_type,
                PlatformVersion.platform_id,
                func.max(PlatformVersion.version),
            )
            .group_by(PlatformVersion.service_type, PlatformVersion.platform_id)
        )
        groups = (await session.exec(latest_stmt)).all()
        for service_type, platform_id, max_version in groups:
            del_stmt = delete(PlatformVersion).where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == platform_id)
                & (PlatformVersion.version != max_version)
                & (PlatformVersion.created < cutoff)
            )
            res = await session.exec(del_stmt)
            deleted_total += res.rowcount or 0
        await session.commit()

    logger.info(
        f"Pruned {deleted_total} expired platform version records older than {retention_days} days"
    )
    return deleted_total


@app.task(name="citadel.tasks.platform_version.prune_expired_platform_versions_task")
def prune_expired_platform_versions_task() -> int:
    """Celery task wrapper to prune expired platform version history daily."""
    return run_async(prune_expired_platform_versions())
