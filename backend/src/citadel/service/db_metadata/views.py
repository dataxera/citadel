# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from citadel.fw.auth import get_current_user
from citadel.fw.model import get_session
from citadel.tasks.db_metadata_tasks import sync_db_metadata_task

from .service import (
    get_sync_status,
    list_children_from_snapshot,
    search_objects,
    set_sync_state,
    sync_source_metadata,
)

router = APIRouter(
    prefix="/db-metadata",
    tags=["db-metadata"],
    dependencies=[Depends(get_current_user)],
)


class TriggerSyncPayload(BaseModel):
    """Optional scope for refreshing a single container or the full source snapshot."""

    catalog: Optional[str] = None
    database: Optional[str] = None
    schema_name: Optional[str] = None
    sync_now: bool = False


@router.get("/{source_type}/{source_id}/search")
async def search_db_metadata(
    source_type: str,
    source_id: int,
    q: str = Query(default="", max_length=255),
    levels: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """Search cached DB object metadata by case-insensitive substring."""
    level_list = [s.strip() for s in levels.split(",") if s.strip()] if levels else None
    result = await search_objects(
        session,
        source_type,
        source_id,
        q,
        levels=level_list,
        limit=limit,
    )
    status = await get_sync_status(session, source_type, source_id)
    result["sync_status"] = status
    return result


@router.get("/{source_type}/{source_id}/children")
async def get_db_metadata_children(
    source_type: str,
    source_id: int,
    level: str = Query(...),
    catalog: Optional[str] = Query(default=None),
    database: Optional[str] = Query(default=None),
    schema: Optional[str] = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    """Return cached immediate children for a container level from the DB snapshot."""
    items = await list_children_from_snapshot(
        session,
        source_type,
        source_id,
        level=level,
        catalog=catalog,
        database=database,
        schema=schema,
    )
    return {
        "data": items,
        "cached": items is not None,
    }


@router.get("/{source_type}/{source_id}/_sync-status")
async def get_db_metadata_sync_status(
    source_type: str,
    source_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Return snapshot sync status and last synced timestamp for a source."""
    return {"data": await get_sync_status(session, source_type, source_id)}


@router.post("/{source_type}/{source_id}/_sync")
async def trigger_db_metadata_sync(
    source_type: str,
    source_id: int,
    payload: Optional[TriggerSyncPayload] = None,
    session: AsyncSession = Depends(get_session),
):
    """Enqueue a full or container-scoped DB metadata snapshot sync."""
    req = payload or TriggerSyncPayload()
    if req.sync_now:
        try:
            result = await sync_source_metadata(
                session,
                source_type,
                source_id,
                catalog=req.catalog,
                database=req.database,
                schema=req.schema_name,
            )
            return {
                "data": result,
                "sync_status": await get_sync_status(session, source_type, source_id),
            }
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    await set_sync_state(session, source_type, source_id, status="syncing", last_error=None)
    sync_db_metadata_task.delay(
        source_type,
        source_id,
        catalog=req.catalog,
        database=req.database,
        schema=req.schema_name,
    )
    return {"data": await get_sync_status(session, source_type, source_id)}
