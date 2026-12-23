# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from citadel.tasks.backup_tasks import sync_doris_backup_repository_task

from .service import DorisBackupService


class CreateDorisSchedulePayload(BaseModel):
    """Request body for creating a Doris backup schedule."""

    name: str
    platform_id: int
    schedule: str = "0 2 * * *"
    enabled: bool = True
    databases: Optional[str] = None
    retention_count: Optional[int] = None


class UpdateDorisSchedulePayload(BaseModel):
    """Request body for updating a Doris backup schedule."""

    name: Optional[str] = None
    schedule: Optional[str] = None
    enabled: Optional[bool] = None
    databases: Optional[str] = None
    retention_count: Optional[int] = None


class TriggerDorisManualBackupPayload(BaseModel):
    """Request body for triggering a manual Doris backup inside a repository."""

    platform_id: int
    backup_id: Optional[str] = None
    databases: Optional[list[str]] = None


class RestoreDorisRepoBackupPayload(BaseModel):
    """Request body for restoring a Doris backup onto an active target cluster."""

    record_id: int
    target_doris_id: int
    databases: Optional[list[str]] = None
    replication_num: Optional[int] = None


@DorisBackupService.model_view(
    "GET",
    "/_schedules",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_schedules(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List backup schedules configured under a Doris backup repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_schedules(repo)}


@DorisBackupService.model_view(
    "POST",
    "/_schedules",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def create_doris_schedule(
    id: int,
    payload: CreateDorisSchedulePayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Create a Doris backup schedule and deploy its Kubernetes CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            enabled=payload.enabled,
            databases=payload.databases,
            retention_count=payload.retention_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@DorisBackupService.model_view(
    "PUT",
    "/_schedules/{schedule_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def update_doris_schedule(
    id: int,
    schedule_id: int,
    payload: UpdateDorisSchedulePayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Update a Doris backup schedule and reconcile its Kubernetes CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.update_schedule(
            repo,
            schedule_id,
            name=payload.name,
            schedule=payload.schedule,
            enabled=payload.enabled,
            databases=payload.databases,
            retention_count=payload.retention_count,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@DorisBackupService.model_view(
    "DELETE",
    "/_schedules/{schedule_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_schedule(
    id: int,
    schedule_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a Doris backup schedule and its Kubernetes CronJob resources."""
    repo = await svc.get(id)
    try:
        result = await svc.delete_schedule(repo, schedule_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"data": result}


@DorisBackupService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_repo_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List DB-backed Doris backup records inside this repository."""
    repo = await svc.get(id)
    records = await svc.list_records(repo)
    if any(r.get("status") in ("pending", "running") for r in records):
        try:
            sync_doris_backup_repository_task.delay(repo.id)
        except Exception:
            pass
    return {"data": records}


@DorisBackupService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def trigger_doris_repo_backup(
    id: int,
    payload: TriggerDorisManualBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Trigger a manual Doris backup Job targeting a cluster and record it in the repository."""
    repo = await svc.get(id)
    try:
        record = await svc.trigger_backup(
            repo,
            platform_id=payload.platform_id,
            backup_id=payload.backup_id,
            databases=payload.databases,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    try:
        sync_doris_backup_repository_task.apply_async(args=[repo.id], countdown=5)
    except Exception:
        pass
    return {"data": record}


@DorisBackupService.model_view(
    "POST",
    "/_backups/sync",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def sync_doris_repo_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Synchronize S3 backup manifests across all clusters into the DB backup records table."""
    repo = await svc.get(id)
    return {"data": await svc.sync_backups(repo)}


@DorisBackupService.model_view(
    "GET",
    "/_backups/{record_id}/logs",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def get_doris_repo_backup_logs(
    id: int,
    record_id: int,
    tail_lines: int = 2000,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Fetch sanitized logs for a Doris backup Job (K8s pods with S3 fallback)."""
    repo = await svc.get(id)
    try:
        data = await svc.get_backup_job_logs(repo, record_id, tail_lines=tail_lines)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"data": data}


@DorisBackupService.model_view(
    "DELETE",
    "/_backups/{record_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_repo_backup(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a Doris backup snapshot and manifest from S3 and remove its DB record."""
    repo = await svc.get(id)
    try:
        result = await svc.delete_backup(repo, record_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"data": result}


@DorisBackupService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def restore_doris_repo_backup(
    id: int,
    payload: RestoreDorisRepoBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Restore a Doris backup from this repository onto an active Doris cluster."""
    repo = await svc.get(id)
    try:
        data = await svc.start_restore(
            repo,
            record_id=payload.record_id,
            target_doris_id=payload.target_doris_id,
            databases=payload.databases,
            replication_num=payload.replication_num,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


router = DorisBackupService.router()
