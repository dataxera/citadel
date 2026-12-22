# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Literal, Optional

from fastapi import Body, Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from .service import DorisPlatformService


class TriggerDorisBackupPayload(BaseModel):
    """Request body for triggering an on-demand coupled Doris SQL snapshot backup."""

    backup_id: Optional[str] = None
    databases: Optional[list[str]] = None


class RestoreDorisBackupPayload(BaseModel):
    """Request body for restoring a coupled Doris SQL snapshot backup."""

    target_mode: Literal["same_cluster", "existing_cluster", "new_cluster"] = "same_cluster"
    backup_id: str
    target_doris_id: Optional[int] = None
    target_name: Optional[str] = None
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    fe_replicas: Optional[int] = None
    be_replicas: Optional[int] = None
    fe_storage_size: Optional[str] = None
    be_storage_size: Optional[str] = None
    databases: Optional[list[str]] = None
    replication_num: Optional[int] = None
    override_s3_storage_id: Optional[int] = None
    override_backup_destination: Optional[str] = None
    deploy: bool = True


@DorisPlatformService.model_view(
    "GET",
    "/_backups",
    dependencies=[require(DorisPlatformService.get_permission("view"))],
)
async def list_doris_backups(
    id: int,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """List coupled Doris S3 backup manifests, CronJob schedule info, Jobs, and restore state."""
    model = await svc.get(id)
    try:
        data = await svc.list_backups(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "POST",
    "/_backups",
    dependencies=[require(DorisPlatformService.get_permission("execute"))],
)
async def trigger_doris_backup(
    id: int,
    payload: TriggerDorisBackupPayload | None = Body(default=None),
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Trigger an on-demand coupled Doris backup Job using native SQL BACKUP SNAPSHOT."""
    model = await svc.get(id)
    try:
        data = await svc.trigger_backup(
            model,
            backup_id=payload.backup_id if payload else None,
            databases=payload.databases if payload else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "GET",
    "/_backups/jobs/{job_name}/logs",
    dependencies=[require(DorisPlatformService.get_permission("view"))],
)
async def get_doris_backup_job_logs(
    id: int,
    job_name: str,
    tail_lines: int = 2000,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Fetch full sanitized logs for a coupled Doris backup Job (K8s pods with S3 fallback)."""
    model = await svc.get(id)
    try:
        data = await svc.get_backup_job_logs(model, job_name, tail_lines=tail_lines)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "GET",
    "/_backups/{backup_id}",
    dependencies=[require(DorisPlatformService.get_permission("view"))],
)
async def get_doris_backup(
    id: int,
    backup_id: str,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Fetch manifest details for a single coupled Doris backup snapshot."""
    model = await svc.get(id)
    try:
        data = await svc.get_backup(model, backup_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "DELETE",
    "/_backups/{backup_id}",
    dependencies=[require(DorisPlatformService.get_permission("execute"))],
)
async def delete_doris_backup(
    id: int,
    backup_id: str,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Delete a coupled Doris backup snapshot from S3 and clean up any manual Job."""
    model = await svc.get(id)
    try:
        data = await svc.delete_backup(model, backup_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "GET",
    "/_databases",
    dependencies=[require(DorisPlatformService.get_permission("view"))],
)
async def list_doris_databases(
    id: int,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """List non-system user databases present in the coupled Doris cluster."""
    model = await svc.get(id)
    try:
        dbs = await svc.list_databases(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": dbs}


@DorisPlatformService.model_view(
    "POST",
    "/_restore",
    dependencies=[require(DorisPlatformService.get_permission("execute"))],
)
async def restore_doris_backup(
    id: int,
    payload: RestoreDorisBackupPayload,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Restore a coupled Doris backup snapshot onto the same, another active, or a new cluster."""
    source_model = await svc.get(id)
    try:
        data = await svc.start_restore(
            source_model,
            target_mode=payload.target_mode,
            backup_id=payload.backup_id,
            target_doris_id=payload.target_doris_id,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            fe_replicas=payload.fe_replicas,
            be_replicas=payload.be_replicas,
            fe_storage_size=payload.fe_storage_size,
            be_storage_size=payload.be_storage_size,
            databases=payload.databases,
            replication_num=payload.replication_num,
            override_s3_storage_id=payload.override_s3_storage_id,
            override_backup_destination=payload.override_backup_destination,
            deploy=payload.deploy,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


@DorisPlatformService.model_view(
    "POST",
    "/_restore-resume",
    dependencies=[require(DorisPlatformService.get_permission("execute"))],
)
async def resume_doris_restore(
    id: int,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """Resume an interrupted or failed coupled Doris SQL restore workflow."""
    model = await svc.get(id)
    try:
        restore_state = await svc.resume_restore(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": await svc.post_process_model(model), "restore_state": restore_state}
