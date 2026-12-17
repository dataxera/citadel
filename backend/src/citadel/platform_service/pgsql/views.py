# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Body, Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from .service import PgSqlPlatformService


class TriggerBackupPayload(BaseModel):
    """Request body for triggering an on-demand PostgreSQL backup."""

    name: Optional[str] = None


class RestoreBackupPayload(BaseModel):
    """Request body for restoring a PostgreSQL backup into a new cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    backup_name: Optional[str] = None
    backup_id: Optional[str] = None
    target_time: Optional[str] = None
    instances: Optional[int] = None
    storage_size: Optional[str] = None
    deploy: bool = True


class CreateReplicaPayload(BaseModel):
    """Request body for creating a PostgreSQL DR replica cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    replication_mode: str = "object_store"
    replica_source_host: Optional[str] = None
    replica_source_port: int = 5432
    instances: Optional[int] = None
    storage_size: Optional[str] = None
    deploy: bool = True


@PgSqlPlatformService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def list_pgsql_backups(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """List CNPG backups and ScheduledBackup status for a PostgreSQL cluster."""
    model = await svc.get(id)
    try:
        data = await svc.list_backups(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@PgSqlPlatformService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def trigger_pgsql_backup(
    id: int,
    payload: TriggerBackupPayload | None = Body(default=None),
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Trigger an on-demand CNPG backup for a PostgreSQL cluster."""
    model = await svc.get(id)
    try:
        data = await svc.trigger_backup(
            model, backup_name=payload.name if payload else None
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@PgSqlPlatformService.model_view(
    "GET",
    "/_backups/{backup_name}",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def get_pgsql_backup(
    id: int,
    backup_name: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Get detailed metadata for a specific CNPG Backup CR."""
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


@PgSqlPlatformService.model_view(
    "DELETE",
    "/_backups/{backup_name}",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def delete_pgsql_backup(
    id: int,
    backup_name: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Delete a CNPG Backup CR belonging to this PostgreSQL cluster."""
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


@PgSqlPlatformService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(PgSqlPlatformService.get_permission("create"))],
)
async def restore_pgsql_backup(
    id: int,
    payload: RestoreBackupPayload,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Provision a new PostgreSQL cluster restored from a backup or PITR timestamp."""
    source_model = await svc.get(id)
    try:
        created = await svc.restore_from_backup(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            backup_name=payload.backup_name,
            backup_id=payload.backup_id,
            target_time=payload.target_time,
            instances=payload.instances,
            storage_size=payload.storage_size,
            deploy=payload.deploy,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@PgSqlPlatformService.model_view(
    "POST",
    "/_create-replica",
    dependencies=[require(PgSqlPlatformService.get_permission("create"))],
)
async def create_pgsql_replica(
    id: int,
    payload: CreateReplicaPayload,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Provision a new PostgreSQL DR replica tracking this primary cluster."""
    source_model = await svc.get(id)
    try:
        created = await svc.create_replica(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            replication_mode=payload.replication_mode,
            replica_source_host=payload.replica_source_host,
            replica_source_port=payload.replica_source_port,
            instances=payload.instances,
            storage_size=payload.storage_size,
            deploy=payload.deploy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@PgSqlPlatformService.model_view(
    "POST",
    "/_promote",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def promote_pgsql_replica(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Enqueue multi-step background promotion of a PostgreSQL DR replica."""
    model = await svc.get(id)
    try:
        dr_state = await svc.start_promote(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@PgSqlPlatformService.model_view(
    "POST",
    "/_dr-resume",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def resume_pgsql_dr_workflow(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Resume an interrupted or failed PostgreSQL DR promote/failback workflow."""
    model = await svc.get(id)
    try:
        dr_state = await svc.resume_dr(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@PgSqlPlatformService.model_view(
    "GET",
    "/_replication-status",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def get_pgsql_replication_status(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Get live DR replication synchronization status for a PostgreSQL replica cluster."""
    model = await svc.get(id)
    try:
        data = await svc.get_replication_status(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}
