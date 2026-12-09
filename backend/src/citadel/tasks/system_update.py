# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.celery_app import app
from citadel.config import get_current_version, settings
from citadel.fw.model import get_engine
from citadel.service.system_update.checker import check_latest_release
from citadel.service.system_update.model import SystemUpdateConfig
from citadel.service.system_update.upgrader import reconcile_running_upgrades
from .base import run_async


async def run_check_for_updates() -> dict:
    """Check for new Citadel releases and reconcile any running upgrade jobs (never auto-upgrades)."""
    engine = get_engine()
    channel = settings.update_channel
    async with AsyncSession(engine) as session:
        cfg = (await session.exec(select(SystemUpdateConfig).limit(1))).first()
        if cfg is not None:
            channel = cfg.channel
        await reconcile_running_upgrades(session)
        await session.commit()

    return await check_latest_release(
        current_version=get_current_version(),
        channel=channel,
        force=True,
    )


@app.task(
    name="citadel.tasks.system_update.check_for_updates_task",
    acks_late=False,
    reject_on_worker_lost=False,
    max_retries=0,
)
def check_for_updates_task() -> dict:
    """Celery Beat task wrapper to periodically check for new Citadel releases."""
    return run_async(run_check_for_updates())
