# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from citadel.tasks.backup_tasks import (
    sync_doris_backup_repository_task,
    sync_doris_ddl_repository_task,
    sync_doris_export_repository_task,
)

from .service import DorisBackupService


class CreateDorisSchedulePayload(BaseModel):
    """Request body for creating a Doris snapshot backup schedule."""

    name: str
    platform_id: int
    schedule: str = "0 2 * * *"
    enabled: bool = True
    databases: Optional[str] = None
    table_scope: Optional[dict[str, Any]] = None
    retention_count: Optional[int] = None


class UpdateDorisSchedulePayload(BaseModel):
    """Request body for updating a Doris snapshot backup schedule."""

    name: Optional[str] = None
    schedule: Optional[str] = None
    enabled: Optional[bool] = None
    databases: Optional[str] = None
    table_scope: Optional[dict[str, Any]] = None
    retention_count: Optional[int] = None


class TriggerDorisManualBackupPayload(BaseModel):
    """Request body for triggering a manual Doris snapshot backup inside a repository."""

    platform_id: int
    backup_id: Optional[str] = None
    databases: Optional[list[str]] = None
    table_scope: Optional[dict[str, Any]] = None


class RestoreDorisRepoBackupPayload(BaseModel):
    """Request body for restoring a Doris snapshot backup onto an active target cluster."""

    record_id: int
    target_doris_id: int
    databases: Optional[list[str]] = None
    replication_num: Optional[int] = None
    reserve_replica: bool = False
    scope_mode: str = "include"
    table_entries: Optional[list[dict[str, Any]]] = None


class CreateDorisDdlSchedulePayload(BaseModel):
    """Request body for creating a Doris DDL & Metadata backup schedule."""

    name: str
    platform_id: int
    schedule: str = "0 3 * * *"
    preset: str = "full_metadata"
    enabled: bool = True
    databases: Optional[str] = None
    include_objects: Optional[dict[str, bool]] = None
    retention_count: Optional[int] = None


class TriggerDorisDdlBackupPayload(BaseModel):
    """Request body for triggering a manual Doris DDL & Metadata backup."""

    platform_id: int
    backup_id: Optional[str] = None
    preset: str = "full_metadata"
    databases: Optional[list[str]] = None
    include_objects: Optional[dict[str, bool]] = None


class RestoreDorisDdlBackupPayload(BaseModel):
    """Request body for restoring a Doris DDL & Metadata backup."""

    record_id: int
    target_doris_id: int
    conflict_mode: str = "skip"
    object_types: Optional[list[str]] = None
    databases: Optional[list[str]] = None


class CreateDorisExportSchedulePayload(BaseModel):
    """Request body for creating a Doris Parquet export schedule."""

    name: str
    platform_id: int
    schedule: str = "0 4 * * *"
    enabled: bool = True
    table_scope: Optional[dict[str, Any]] = None
    parallelism: int = 1
    retention_count: Optional[int] = None


class TriggerDorisExportBackupPayload(BaseModel):
    """Request body for triggering a manual Doris Parquet export."""

    platform_id: int
    backup_id: Optional[str] = None
    table_scope: Optional[dict[str, Any]] = None
    parallelism: int = 1


class RestoreDorisExportBackupPayload(BaseModel):
    """Request body for restoring exported Parquet data via S3 TVF."""

    record_id: int
    target_doris_id: int
    target_database: Optional[str] = None
    table_mappings: Optional[dict[str, str]] = None
    truncate_before_load: bool = False


# ------------------------------------------------------------------
# Live Metadata Discovery Endpoints
# ------------------------------------------------------------------


@DorisBackupService.model_view(
    "GET",
    "/_metadata/{platform_id}/databases",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def discover_doris_databases(
    id: int,
    platform_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Discover non-system databases on an online Doris cluster."""
    await svc.get(id)
    try:
        return {"data": await svc.list_cluster_databases(platform_id)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_metadata/{platform_id}/databases/{database}/tables",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def discover_doris_tables(
    id: int,
    platform_id: int,
    database: str,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Discover tables, views, and MTMVs inside a Doris database."""
    await svc.get(id)
    try:
        return {"data": await svc.list_cluster_tables(platform_id, database)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_metadata/{platform_id}/databases/{database}/tables/{table}/partitions",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def discover_doris_partitions(
    id: int,
    platform_id: int,
    database: str,
    table: str,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Discover partitions for a Doris table."""
    await svc.get(id)
    try:
        return {"data": await svc.list_cluster_partitions(platform_id, database, table)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_metadata/{platform_id}/catalogs",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def discover_doris_catalogs(
    id: int,
    platform_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Discover external catalogs on an online Doris cluster."""
    await svc.get(id)
    try:
        return {"data": await svc.list_cluster_catalogs(platform_id)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Snapshots Endpoints (db / table / partition + rename)
# ------------------------------------------------------------------


@DorisBackupService.model_view(
    "GET",
    "/_schedules",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_schedules(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List snapshot backup schedules configured under a Doris backup repository."""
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
    """Create a Doris snapshot backup schedule and deploy its Kubernetes CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            enabled=payload.enabled,
            databases=payload.databases,
            table_scope=payload.table_scope,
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
    """Update a Doris snapshot backup schedule and reconcile its Kubernetes CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.update_schedule(
            repo,
            schedule_id,
            name=payload.name,
            schedule=payload.schedule,
            enabled=payload.enabled,
            databases=payload.databases,
            table_scope=payload.table_scope,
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
    """Delete a Doris snapshot backup schedule and its Kubernetes CronJob resources."""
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
    """List DB-backed Doris snapshot backup records inside this repository."""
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
    """Trigger a manual Doris snapshot backup Job targeting a cluster."""
    repo = await svc.get(id)
    try:
        record = await svc.trigger_backup(
            repo,
            platform_id=payload.platform_id,
            backup_id=payload.backup_id,
            databases=payload.databases,
            table_scope=payload.table_scope,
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
    """Synchronize S3 snapshot backup manifests into the DB records table."""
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
    """Fetch sanitized logs for a Doris snapshot backup Job."""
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
    """Delete a Doris snapshot backup and manifest from S3 and remove its DB record."""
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
    """Restore a Doris snapshot backup onto an active Doris cluster."""
    repo = await svc.get(id)
    try:
        data = await svc.start_restore(
            repo,
            record_id=payload.record_id,
            target_doris_id=payload.target_doris_id,
            databases=payload.databases,
            replication_num=payload.replication_num,
            reserve_replica=payload.reserve_replica,
            scope_mode=payload.scope_mode,
            table_entries=payload.table_entries,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


# ------------------------------------------------------------------
# DDL & Metadata Backup Endpoints
# ------------------------------------------------------------------


@DorisBackupService.model_view(
    "GET",
    "/_ddl/schedules",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_ddl_schedules(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List DDL & Metadata backup schedules in this repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_ddl_schedules(repo)}


@DorisBackupService.model_view(
    "POST",
    "/_ddl/schedules",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def create_doris_ddl_schedule(
    id: int,
    payload: CreateDorisDdlSchedulePayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Create a DDL & Metadata backup schedule and deploy its CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_ddl_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            preset=payload.preset,
            enabled=payload.enabled,
            databases=payload.databases,
            include_objects=payload.include_objects,
            retention_count=payload.retention_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@DorisBackupService.model_view(
    "DELETE",
    "/_ddl/schedules/{schedule_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_ddl_schedule(
    id: int,
    schedule_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a DDL & Metadata backup schedule and its CronJob resources."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_ddl_schedule(repo, schedule_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_ddl/backups",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_ddl_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List DDL & Metadata backup records in this repository."""
    repo = await svc.get(id)
    records = await svc.list_ddl_records(repo)
    if any(r.get("status") in ("pending", "running") for r in records):
        try:
            sync_doris_ddl_repository_task.delay(repo.id)
        except Exception:
            pass
    return {"data": records}


@DorisBackupService.model_view(
    "POST",
    "/_ddl/backups",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def trigger_doris_ddl_backup(
    id: int,
    payload: TriggerDorisDdlBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Trigger a manual DDL & Metadata backup Job."""
    repo = await svc.get(id)
    try:
        rec = await svc.trigger_ddl_backup(
            repo,
            platform_id=payload.platform_id,
            backup_id=payload.backup_id,
            preset=payload.preset,
            databases=payload.databases,
            include_objects=payload.include_objects,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    try:
        sync_doris_ddl_repository_task.apply_async(args=[repo.id], countdown=5)
    except Exception:
        pass
    return {"data": rec}


@DorisBackupService.model_view(
    "POST",
    "/_ddl/backups/sync",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def sync_doris_ddl_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Synchronize DDL & Metadata manifests from S3."""
    repo = await svc.get(id)
    return {"data": await svc.sync_ddl_backups(repo)}


@DorisBackupService.model_view(
    "GET",
    "/_ddl/backups/{record_id}/sql",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def get_doris_ddl_sql(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Fetch schema.sql preview for a DDL & Metadata backup."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.get_ddl_bundle_sql(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_ddl/backups/{record_id}/logs",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def get_doris_ddl_logs(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Fetch sanitized logs for a DDL & Metadata backup."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.get_ddl_backup_logs(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "DELETE",
    "/_ddl/backups/{record_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_ddl_backup(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a DDL & Metadata backup from S3 and its DB record."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_ddl_backup(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "POST",
    "/_ddl/restore",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def restore_doris_ddl_backup(
    id: int,
    payload: RestoreDorisDdlBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Restore a DDL & Metadata backup onto an active Doris cluster."""
    repo = await svc.get(id)
    try:
        return {
            "data": await svc.start_ddl_restore(
                repo,
                record_id=payload.record_id,
                target_doris_id=payload.target_doris_id,
                conflict_mode=payload.conflict_mode,
                object_types=payload.object_types,
                databases=payload.databases,
            )
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Parquet Data Export Endpoints
# ------------------------------------------------------------------


@DorisBackupService.model_view(
    "GET",
    "/_exports/schedules",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_export_schedules(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List Parquet export schedules in this repository."""
    repo = await svc.get(id)
    return {"data": await svc.list_export_schedules(repo)}


@DorisBackupService.model_view(
    "POST",
    "/_exports/schedules",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def create_doris_export_schedule(
    id: int,
    payload: CreateDorisExportSchedulePayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Create a Parquet export schedule and deploy its CronJob."""
    repo = await svc.get(id)
    try:
        sched = await svc.create_export_schedule(
            repo,
            name=payload.name,
            platform_id=payload.platform_id,
            schedule=payload.schedule,
            enabled=payload.enabled,
            table_scope=payload.table_scope,
            parallelism=payload.parallelism,
            retention_count=payload.retention_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": sched}


@DorisBackupService.model_view(
    "DELETE",
    "/_exports/schedules/{schedule_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_export_schedule(
    id: int,
    schedule_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a Parquet export schedule and its CronJob resources."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_export_schedule(repo, schedule_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "GET",
    "/_exports/backups",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def list_doris_export_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """List Parquet export records in this repository."""
    repo = await svc.get(id)
    records = await svc.list_export_records(repo)
    if any(r.get("status") in ("pending", "running") for r in records):
        try:
            sync_doris_export_repository_task.delay(repo.id)
        except Exception:
            pass
    return {"data": records}


@DorisBackupService.model_view(
    "POST",
    "/_exports/backups",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def trigger_doris_export_backup(
    id: int,
    payload: TriggerDorisExportBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Trigger a manual Parquet export Job."""
    repo = await svc.get(id)
    try:
        rec = await svc.trigger_export_backup(
            repo,
            platform_id=payload.platform_id,
            backup_id=payload.backup_id,
            table_scope=payload.table_scope,
            parallelism=payload.parallelism,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    try:
        sync_doris_export_repository_task.apply_async(args=[repo.id], countdown=5)
    except Exception:
        pass
    return {"data": rec}


@DorisBackupService.model_view(
    "POST",
    "/_exports/backups/sync",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def sync_doris_export_backups(
    id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Synchronize Parquet export manifests from S3."""
    repo = await svc.get(id)
    return {"data": await svc.sync_export_backups(repo)}


@DorisBackupService.model_view(
    "GET",
    "/_exports/backups/{record_id}/logs",
    dependencies=[require(DorisBackupService.get_permission("view"))],
)
async def get_doris_export_logs(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Fetch sanitized logs for a Parquet export."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.get_export_backup_logs(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "DELETE",
    "/_exports/backups/{record_id}",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def delete_doris_export_backup(
    id: int,
    record_id: int,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Delete a Parquet export from S3 and its DB record."""
    repo = await svc.get(id)
    try:
        return {"data": await svc.delete_export_backup(repo, record_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@DorisBackupService.model_view(
    "POST",
    "/_exports/restore",
    dependencies=[require(DorisBackupService.get_permission("execute"))],
)
async def restore_doris_export_backup(
    id: int,
    payload: RestoreDorisExportBackupPayload,
    svc: DorisBackupService = Depends(DorisBackupService.get_service),
):
    """Restore exported Parquet data into an active Doris cluster via S3 TVF."""
    repo = await svc.get(id)
    try:
        return {
            "data": await svc.start_export_restore(
                repo,
                record_id=payload.record_id,
                target_doris_id=payload.target_doris_id,
                target_database=payload.target_database,
                table_mappings=payload.table_mappings,
                truncate_before_load=payload.truncate_before_load,
            )
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


router = DorisBackupService.router()
