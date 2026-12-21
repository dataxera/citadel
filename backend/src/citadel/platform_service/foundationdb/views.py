# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Body, Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from .service import FoundationDBPlatformService


class TriggerFDBBackupPayload(BaseModel):
    """Request body for triggering an on-demand FoundationDB snapshot backup."""

    name: Optional[str] = None


class UpdateFDBBackupStatePayload(BaseModel):
    """Request body for updating continuous FoundationDBBackup state."""

    backup_state: str


class KeyRangePayload(BaseModel):
    """Optional key range restriction for FoundationDBRestore."""

    start: str
    end: str


class RestoreFDBBackupPayload(BaseModel):
    """Request body for restoring a FoundationDB backup into a new cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    backup_name: Optional[str] = None
    log_storage_size: Optional[str] = None
    storage_size: Optional[str] = None
    key_ranges: Optional[list[KeyRangePayload]] = None
    deploy: bool = True


class CreateFDBReplicaPayload(BaseModel):
    """Request body for creating a FoundationDB DR replica cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    dr_tag: str = "default"
    dr_agent_count: int = 2
    replica_source_connection_string: Optional[str] = None
    log_storage_size: Optional[str] = None
    storage_size: Optional[str] = None
    deploy: bool = True


class PromoteFDBPayload(BaseModel):
    """Request body for promoting a FoundationDB DR replica cluster."""

    repoint_dependents: bool = True


@FoundationDBPlatformService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(FoundationDBPlatformService.get_permission("view"))],
)
async def list_foundationdb_backups(
    id: int,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """List continuous FoundationDBBackup status, on-demand snapshot Jobs, and restores."""
    model = await svc.get(id)
    try:
        data = await svc.list_backups(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(FoundationDBPlatformService.get_permission("execute"))],
)
async def trigger_foundationdb_backup(
    id: int,
    payload: TriggerFDBBackupPayload | None = Body(default=None),
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Trigger an on-demand one-shot FoundationDB snapshot backup Job."""
    model = await svc.get(id)
    try:
        data = await svc.trigger_backup(
            model, backup_name=payload.name if payload else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_backups/state",
    dependencies=[require(FoundationDBPlatformService.get_permission("execute"))],
)
async def update_foundationdb_backup_state(
    id: int,
    payload: UpdateFDBBackupStatePayload,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Pause, resume, start, or stop the continuous FoundationDBBackup CR."""
    model = await svc.get(id)
    try:
        data = await svc.update_backup_state(model, payload.backup_state)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "GET",
    "/_backups/{backup_name}",
    dependencies=[require(FoundationDBPlatformService.get_permission("view"))],
)
async def get_foundationdb_backup(
    id: int,
    backup_name: str,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Get detailed metadata for a FoundationDB continuous backup CR or snapshot Job."""
    model = await svc.get(id)
    try:
        data = await svc.get_backup(model, backup_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "DELETE",
    "/_backups/{backup_name}",
    dependencies=[require(FoundationDBPlatformService.get_permission("execute"))],
)
async def delete_foundationdb_backup(
    id: int,
    backup_name: str,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Delete an on-demand FoundationDB backup Job belonging to this cluster."""
    model = await svc.get(id)
    try:
        data = await svc.delete_backup(model, backup_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(FoundationDBPlatformService.get_permission("create"))],
)
async def restore_foundationdb_backup(
    id: int,
    payload: RestoreFDBBackupPayload,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Provision a new FoundationDB cluster restored from a backup via FoundationDBRestore."""
    source_model = await svc.get(id)
    try:
        created = await svc.restore_from_backup(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            backup_name=payload.backup_name,
            log_storage_size=payload.log_storage_size,
            storage_size=payload.storage_size,
            key_ranges=[kr.model_dump() for kr in payload.key_ranges]
            if payload.key_ranges
            else None,
            deploy=payload.deploy,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_create-replica",
    dependencies=[require(FoundationDBPlatformService.get_permission("create"))],
)
async def create_foundationdb_replica(
    id: int,
    payload: CreateFDBReplicaPayload,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Provision a new FoundationDB DR replica tracking this primary cluster."""
    source_model = await svc.get(id)
    try:
        created = await svc.create_replica(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            dr_tag=payload.dr_tag,
            dr_agent_count=payload.dr_agent_count,
            replica_source_connection_string=payload.replica_source_connection_string,
            log_storage_size=payload.log_storage_size,
            storage_size=payload.storage_size,
            deploy=payload.deploy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_promote",
    dependencies=[require(FoundationDBPlatformService.get_permission("execute"))],
)
async def promote_foundationdb_replica(
    id: int,
    payload: PromoteFDBPayload | None = Body(default=None),
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Enqueue multi-step background promotion of a FoundationDB DR replica."""
    model = await svc.get(id)
    try:
        dr_state = await svc.start_promote(
            model,
            repoint_dependents=payload.repoint_dependents if payload is not None else True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@FoundationDBPlatformService.model_view(
    "GET",
    "/_doris-dependents",
    dependencies=[require(FoundationDBPlatformService.get_permission("view"))],
)
async def list_foundationdb_doris_dependents(
    id: int,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """List active decoupled Apache Doris clusters dependent on this primary or replica source FDB."""
    model = await svc.get(id)
    try:
        data = await svc.list_dependent_doris(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@FoundationDBPlatformService.model_view(
    "POST",
    "/_dr-resume",
    dependencies=[require(FoundationDBPlatformService.get_permission("execute"))],
)
async def resume_foundationdb_dr_workflow(
    id: int,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Resume an interrupted or failed FoundationDB DR promote workflow."""
    model = await svc.get(id)
    try:
        dr_state = await svc.resume_dr(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@FoundationDBPlatformService.model_view(
    "GET",
    "/_replication-status",
    dependencies=[require(FoundationDBPlatformService.get_permission("view"))],
)
async def get_foundationdb_replication_status(
    id: int,
    svc: FoundationDBPlatformService = Depends(FoundationDBPlatformService.get_service),
):
    """Get live DR replication synchronization status for a FoundationDB replica cluster."""
    model = await svc.get(id)
    try:
        data = await svc.get_replication_status(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}
