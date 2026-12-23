# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.tasks.backup_tasks import sync_pgsql_backup_repository_task

from .service import PgSqlBackupService


class CreatePgSqlSchedulePayload(BaseModel):
    """Request body for creating a PostgreSQL backup schedule."""

    name: str
    platform_id: int
    schedule: str = "0 2 * * *"
    enabled: bool = True
    backup_owner_reference: str = "self"


class UpdatePgSqlSchedulePayload(BaseModel):
    """Request body for updating a PostgreSQL backup schedule."""

    name: Optional[str] = None
    schedule: Optional[str] = None
    enabled: Optional[bool] = None
    backup_owner_reference: Optional[str] = None


class TriggerPgSqlManualBackupPayload(BaseModel):
    """Request body for triggering a manual PostgreSQL backup inside a repository."""

    platform_id: int
    name: Optional[str] = None


class RestorePgSqlBackupPayload(BaseModel):
    """Request body for restoring a PostgreSQL backup into a new cluster."""

    record_id: Optional[int] = None
    source_cluster_name: Optional[str] = None
    cluster_s3_key: Optional[str] = None
    backup_id: Optional[str] = None
    target_name: str
    target_title: Optional[str] = None
    target_project_id: int
    target_time: Optional[str] = None
    instances: int = 3
    storage_size: str = "5Gi"
    deploy: bool = True


@PgSqlBackupService.model_view(
    "GET",
    "/_clusters",
    dependencies=[require(PgSqlBackupService.get_permission("view"))],
)
async def list_linked_pgsql_clusters(
    id: int,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """List PostgreSQL clusters linked to this backup repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_linked_clusters(repo)}


@PgSqlBackupService.model_view(
    "GET",
    "/_schedules",
    dependencies=[require(PgSqlBackupService.get_permission("view"))],
)
async def list_pgsql_schedules(
    id: int,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """List backup schedules configured under a PostgreSQL backup repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_schedules(repo)}


@PgSqlBackupService.model_view(
    "POST",
    "/_schedules",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def create_pgsql_schedule(
    id: int,
    payload: CreatePgSqlSchedulePayload,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Create a backup schedule and reconcile its CNPG ScheduledBackup CR."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            enabled=payload.enabled,
            backup_owner_reference=payload.backup_owner_reference,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@PgSqlBackupService.model_view(
    "PUT",
    "/_schedules/{schedule_id}",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def update_pgsql_schedule(
    id: int,
    schedule_id: int,
    payload: UpdatePgSqlSchedulePayload,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Update a PostgreSQL backup schedule and reconcile its CNPG ScheduledBackup CR."""
    repo = await svc.get(id)
    try:
        sched = await svc.update_schedule(
            repo,
            schedule_id,
            name=payload.name,
            schedule=payload.schedule,
            enabled=payload.enabled,
            backup_owner_reference=payload.backup_owner_reference,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@PgSqlBackupService.model_view(
    "DELETE",
    "/_schedules/{schedule_id}",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def delete_pgsql_schedule(
    id: int,
    schedule_id: int,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Delete a PostgreSQL backup schedule and its CNPG ScheduledBackup CR."""
    repo = await svc.get(id)
    try:
        result = await svc.delete_schedule(repo, schedule_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"data": result}


@PgSqlBackupService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(PgSqlBackupService.get_permission("view"))],
)
async def list_pgsql_repo_backups(
    id: int,
    source_cluster: Optional[str] = None,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """List DB-backed PostgreSQL backup records inside this repository."""
    repo = await svc.get(id)
    records = await svc.list_records(repo, source_cluster=source_cluster)
    if any(r.get("status") in ("pending", "running") for r in records):
        try:
            sync_pgsql_backup_repository_task.delay(repo.id)
        except Exception:
            pass
    return {"data": records}


@PgSqlBackupService.model_view(
    "GET",
    "/_wal-backups",
    dependencies=[require(PgSqlBackupService.get_permission("view"))],
)
async def list_pgsql_repo_wal_backups(
    id: int,
    source_cluster: Optional[str] = None,
    limit: int = 500,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """List continuous CNPG Barman WAL segments stored in this repository."""
    repo = await svc.get(id)
    try:
        data = await svc.list_wal_backups(
            repo, source_cluster=source_cluster, limit=limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@PgSqlBackupService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def trigger_pgsql_repo_backup(
    id: int,
    payload: TriggerPgSqlManualBackupPayload,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Trigger an on-demand CNPG Backup CR and record it in the repository."""
    repo = await svc.get(id)
    try:
        record = await svc.trigger_backup(
            repo,
            platform_id=payload.platform_id,
            backup_name=payload.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    try:
        sync_pgsql_backup_repository_task.apply_async(args=[repo.id], countdown=5)
    except Exception:
        pass
    return {"data": record}


@PgSqlBackupService.model_view(
    "POST",
    "/_backups/sync",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def sync_pgsql_repo_backups(
    id: int,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Synchronize CNPG Backup CRs from linked clusters into the DB backup records table."""
    repo = await svc.get(id)
    return {"data": await svc.sync_backups(repo)}


@PgSqlBackupService.model_view(
    "DELETE",
    "/_backups/{record_id}",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def delete_pgsql_repo_backup(
    id: int,
    record_id: int,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Delete a PostgreSQL backup record and its CNPG Backup CR if reachable."""
    repo = await svc.get(id)
    try:
        result = await svc.delete_backup(repo, record_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"data": result}


@PgSqlBackupService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(PgSqlBackupService.get_permission("execute"))],
)
async def restore_pgsql_repo_backup(
    id: int,
    payload: RestorePgSqlBackupPayload,
    svc: PgSqlBackupService = Depends(PgSqlBackupService.get_service),
):
    """Restore a PostgreSQL backup from this repository into a new PgSqlPlatform cluster."""
    repo = await svc.get(id)
    try:
        created = await svc.restore_backup(
            repo,
            record_id=payload.record_id,
            source_cluster_name=payload.source_cluster_name,
            cluster_s3_key_override=payload.cluster_s3_key,
            backup_id=payload.backup_id,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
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

    pgsql_svc = PgSqlPlatformService(svc.request, svc.session)
    return {"data": await pgsql_svc.post_process_model(created)}


router = PgSqlBackupService.router()
