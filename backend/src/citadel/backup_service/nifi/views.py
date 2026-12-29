# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require

from .service import NifiBackupService


class CreateNifiSchedulePayload(BaseModel):
    """Request body for creating a NiFi file backup schedule."""

    name: str
    platform_id: int
    schedule: str = "0 2 * * *"
    enabled: bool = True
    include_state: bool = False
    retention_policy: Optional[str] = None


class UpdateNifiSchedulePayload(BaseModel):
    """Request body for updating a NiFi file backup schedule."""

    name: Optional[str] = None
    schedule: Optional[str] = None
    enabled: Optional[bool] = None
    include_state: Optional[bool] = None
    retention_policy: Optional[str] = None


class TriggerNifiManualBackupPayload(BaseModel):
    """Request body for triggering a manual NiFi file backup."""

    platform_id: int
    backup_id: Optional[str] = None
    include_state: bool = False


class RestoreNifiBackupPayload(BaseModel):
    """Request body for restoring a NiFi flow.json.gz archive into target NiFi pods."""

    record_id: int
    target_nifi_id: int
    restore_state: bool = False
    restart_pods: bool = True


# ------------------------------------------------------------------
# Schedules Endpoints
# ------------------------------------------------------------------


@NifiBackupService.model_view(
    "GET",
    "/_schedules",
    dependencies=[require(NifiBackupService.get_permission("view"))],
)
async def list_nifi_schedules(
    id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """List file backup schedules configured under a NiFi backup repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_schedules(repo)}


@NifiBackupService.model_view(
    "POST",
    "/_schedules",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def create_nifi_schedule(
    id: int,
    payload: CreateNifiSchedulePayload,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Create a NiFi file backup schedule."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            enabled=payload.enabled,
            include_state=payload.include_state,
            retention_policy=payload.retention_policy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"data": sched}


@NifiBackupService.model_view(
    "PUT",
    "/_schedules/{schedule_id}",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def update_nifi_schedule(
    id: int,
    schedule_id: int,
    payload: UpdateNifiSchedulePayload,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Update a NiFi file backup schedule."""
    repo = await svc.get(id)
    try:
        sched = await svc.update_schedule(
            repo,
            schedule_id,
            name=payload.name,
            schedule=payload.schedule,
            enabled=payload.enabled,
            include_state=payload.include_state,
            retention_policy=payload.retention_policy,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"data": sched}


@NifiBackupService.model_view(
    "DELETE",
    "/_schedules/{schedule_id}",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def delete_nifi_schedule(
    id: int,
    schedule_id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Delete a NiFi file backup schedule."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_schedule(repo, schedule_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Snapshots Endpoints
# ------------------------------------------------------------------


@NifiBackupService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(NifiBackupService.get_permission("view"))],
)
async def list_nifi_repo_backups(
    id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """List DB-backed NiFi backup records inside this repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_records(repo)}


@NifiBackupService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def trigger_nifi_repo_backup(
    id: int,
    payload: TriggerNifiManualBackupPayload,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Trigger an immediate file-copy backup (flow.json.gz + optional state/) to S3."""
    repo = await svc.get(id)
    try:
        record = await svc.trigger_backup(
            repo,
            platform_id=payload.platform_id,
            backup_id=payload.backup_id,
            include_state=payload.include_state,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if record.status == "failed":
        raise HTTPException(
            status_code=502,
            detail=record.error_message or "NiFi backup failed. View logs for details.",
        )
    return {"data": record}


@NifiBackupService.model_view(
    "POST",
    "/_backups/sync",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def sync_nifi_repo_backups(
    id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Synchronize S3 NiFi backup manifests into the DB records table."""
    repo = await svc.get(id)
    return {"data": await svc.sync_backups(repo)}


@NifiBackupService.model_view(
    "GET",
    "/_backups/{record_id}/logs",
    dependencies=[require(NifiBackupService.get_permission("view"))],
)
async def get_nifi_repo_backup_logs(
    id: int,
    record_id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Fetch execution logs for a NiFi backup record."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.get_backup_logs(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@NifiBackupService.model_view(
    "DELETE",
    "/_backups/{record_id}",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def delete_nifi_repo_backup(
    id: int,
    record_id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Delete a NiFi backup archive and manifest from S3 and remove its DB record."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_backup(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Restore Endpoints
# ------------------------------------------------------------------


@NifiBackupService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(NifiBackupService.get_permission("execute"))],
)
async def restore_nifi_repo_backup(
    id: int,
    payload: RestoreNifiBackupPayload,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Restore flow.json.gz (and optional state/) from S3 into target NiFi pods."""
    repo = await svc.get(id)
    try:
        result = await svc.trigger_restore(
            repo,
            record_id=payload.record_id,
            target_nifi_id=payload.target_nifi_id,
            restore_state=payload.restore_state,
            restart_pods=payload.restart_pods,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if result.get("status") == "failed":
        raise HTTPException(
            status_code=502,
            detail=result.get("error") or "NiFi restore failed. View logs for details.",
        )
    return {"data": result}


@NifiBackupService.model_view(
    "GET",
    "/_restores",
    dependencies=[require(NifiBackupService.get_permission("view"))],
)
async def list_nifi_repo_restores(
    id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """List NiFi restore history entries tracked via BackgroundTaskRun."""
    repo = await svc.get(id)
    return {"data": await svc.list_restores(repo)}


@NifiBackupService.model_view(
    "GET",
    "/_restores/{task_run_id}/logs",
    dependencies=[require(NifiBackupService.get_permission("view"))],
)
async def get_nifi_repo_restore_logs(
    id: int,
    task_run_id: int,
    svc: NifiBackupService = Depends(NifiBackupService.get_service),
):
    """Fetch execution logs for a NiFi restore task run."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.get_restore_logs(repo, task_run_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


router = NifiBackupService.router()
