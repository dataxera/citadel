# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import logging

from citadel.celery_app import app as celery_app
from citadel.fw.model import AsyncSession, get_engine
from citadel.service.db_metadata.service import (
    list_active_sync_targets,
    set_sync_state,
    sync_source_metadata,
)

logger = logging.getLogger(__name__)


async def _run_sync(
    source_type: str,
    source_id: int,
    *,
    catalog: str | None = None,
    database: str | None = None,
    schema: str | None = None,
) -> dict:
    """Execute a metadata snapshot sync inside its own database session."""
    async with AsyncSession(get_engine()) as session:
        await set_sync_state(session, source_type, source_id, status="syncing", last_error=None)
        await session.commit()
        try:
            result = await sync_source_metadata(
                session,
                source_type,
                source_id,
                catalog=catalog,
                database=database,
                schema=schema,
            )
            await session.commit()
            return result
        except Exception as exc:
            await session.rollback()
            await set_sync_state(
                session,
                source_type,
                source_id,
                status="failed",
                last_error=str(exc)[:1000],
            )
            await session.commit()
            raise


@celery_app.task(name="citadel.tasks.db_metadata_tasks.sync_db_metadata_task")
def sync_db_metadata_task(
    source_type: str,
    source_id: int,
    catalog: str | None = None,
    database: str | None = None,
    schema: str | None = None,
) -> dict:
    """Celery task to sync DB object metadata for a source or single container."""
    return asyncio.run(
        _run_sync(
            source_type,
            source_id,
            catalog=catalog,
            database=database,
            schema=schema,
        )
    )


async def _enqueue_all_active() -> int:
    """Enqueue metadata sync tasks for all active Doris/PgSQL/Trino clusters."""
    async with AsyncSession(get_engine()) as session:
        targets = await list_active_sync_targets(session)
    for stype, sid in targets:
        sync_db_metadata_task.delay(stype, sid)
    return len(targets)


@celery_app.task(name="citadel.tasks.db_metadata_tasks.sync_all_active_db_metadata_task")
def sync_all_active_db_metadata_task() -> dict:
    """Periodic Celery beat task to refresh DB metadata snapshots hourly."""
    count = asyncio.run(_enqueue_all_active())
    return {"enqueued": count}
