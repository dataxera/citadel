# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
import tempfile
from typing import Any

from kubernetes import client, config
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select

from citadel.backup_service.base import (
    BackupServiceBase,
    parse_s3_uri,
    validate_cron_expression,
)
from citadel.fw.auth import get_current_user
from citadel.fw.exc import FieldValidationError
from citadel.fw.model import ts_now
from citadel.fw.service import Service
from citadel.platform_service.nifi.model import NifiPlatform
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.service.project.model import Project
from citadel.service.s3_storage.service import S3StorageService
from citadel.tasks.tracker import BackgroundTaskRun, create_task_run
from citadel.crypto import decrypt_password, encrypt_password

from . import permission
from .backup_helpers import (
    archive_key,
    build_s3_client,
    delete_s3_nifi_backup_and_manifest,
    exec_read_nifi_files_in_pod,
    exec_restore_nifi_files_in_pod,
    extract_sensitive_props_key_from_archive,
    find_all_nifi_pods,
    find_ready_nifi_pod,
    flow_backup_prefix,
    list_all_repo_nifi_manifests,
    manifest_key,
    prune_expired_scheduled_backups,
    should_use_path_style,
    validate_backup_id,
)
from .model import (
    NifiBackupRecord,
    NifiBackupRepository,
    NifiBackupSchedule,
    validate_retention_policy,
)

logger = logging.getLogger(__name__)


def _decrypt_or_raw(value: str | None) -> str:
    """Decrypt a Fernet-encrypted value, returning raw text if legacy plaintext."""
    if not value:
        return ""
    try:
        return decrypt_password(value)
    except Exception:
        return value


def _parse_iso_dt(value: Any) -> datetime | None:
    """Parse an ISO8601 timestamp string into a timezone-aware datetime."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_manifest_status(status: str | None) -> str:
    """Map NiFi backup manifest status values to BackupRecordBase status literals."""
    normalized = (status or "pending").strip().lower()
    if normalized in ("completed", "finished", "success"):
        return "completed"
    if normalized in ("running", "in_progress"):
        return "running"
    if normalized in ("failed", "error"):
        return "failed"
    return "pending"


def _build_k8s_client(kubeconfig: str | None) -> client.ApiClient:
    """Construct a Kubernetes ApiClient from kubeconfig YAML or in-cluster config."""
    if kubeconfig is None:
        config.load_incluster_config()
        return client.ApiClient()
    with tempfile.NamedTemporaryFile(mode="w") as kf:
        kf.write(kubeconfig)
        kf.flush()
        return config.new_client_from_config(config_file=kf.name)


class NifiBackupService(Service[NifiBackupRepository], BackupServiceBase):
    """Global service managing file-based Apache NiFi flow backups, schedules, and restores."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[NifiBackupRepository]:
        """Return the SQLModel class for NiFi backup repositories."""
        return NifiBackupRepository

    @classmethod
    def service_path(cls) -> str:
        """Return the API route prefix for NiFi backup repositories."""
        return "/backup/nifi"

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets for NiFi backup repositories."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Repository name and description.",
                "order": 0,
                "fields": ["name", "title", "description"],
            },
            {
                "id": "storage",
                "label": "S3 Storage",
                "description": "S3 bucket and prefix used to store NiFi flow.json.gz backup archives.",
                "order": 1,
                "fields": ["s3_storage_id", "backup_destination"],
            },
            {
                "id": "policy",
                "label": "Retention Policy",
                "description": "Time-based retention duration for pruning expired scheduled backups.",
                "order": 2,
                "fields": ["retention_policy"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widget metadata for NiFi backup repository fields."""
        base = cls.base_widgets()
        base.update(
            {
                "retention_policy": {
                    "order": 20,
                    "label": "Retention Policy",
                    "fieldset": "policy",
                    "placeholder": "30d",
                    "description": "Duration for scheduled backup pruning (e.g. 24h, 7d, 30d, 4w).",
                },
            }
        )
        return base

    async def _validate_s3_storage(self, s3_storage_id: int) -> None:
        """Ensure the referenced S3 storage connection exists."""
        s3_svc = S3StorageService(self.request, self.session)
        s3 = await s3_svc.get(s3_storage_id)
        if not s3:
            raise FieldValidationError(
                field_location=["s3_storage_id"],
                message=f"S3 Storage {s3_storage_id} not found",
            )

    async def create(self, data: NifiBackupRepository) -> NifiBackupRepository:
        """Create a new NiFi backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().create(data)

    async def update(
        self, model_id: int, data: NifiBackupRepository
    ) -> NifiBackupRepository:
        """Update an existing NiFi backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().update(model_id, data)

    def _nifi_svc(self) -> NifiPlatformService:
        """Instantiate NifiPlatformService sharing the current request and DB session."""
        return NifiPlatformService(self.request, self.session)

    async def _get_project_name(self, project_id: int | None) -> str | None:
        """Resolve a project's display name or slug by ID."""
        if not project_id:
            return None
        proj = await self.session.get(Project, project_id)
        return (proj.title or proj.name) if proj else None

    async def _resolve_repo_s3(self, repo: NifiBackupRepository) -> dict[str, Any]:
        """Resolve S3 storage credentials and parsed bucket/prefix for a repository."""
        s3_svc = S3StorageService(self.request, self.session)
        s3_storage = await s3_svc.get(repo.s3_storage_id)
        if not s3_storage:
            raise ValueError(f"S3 storage {repo.s3_storage_id} not found")
        bucket, prefix = parse_s3_uri(repo.backup_destination)
        secret_key = _decrypt_or_raw(s3_storage.secret_key or "")
        endpoint = (s3_storage.endpoint_url or "").strip()
        return {
            "storage": s3_storage,
            "bucket": bucket,
            "prefix": prefix,
            "location": repo.backup_destination.rstrip("/"),
            "endpoint": endpoint,
            "region": s3_storage.region or "us-east-1",
            "access_key": s3_storage.access_key or "",
            "secret_key": secret_key,
            "verify_ssl": bool(s3_storage.verify_ssl),
            "use_path_style": should_use_path_style(endpoint),
        }

    # ------------------------------------------------------------------
    # Schedules (executed via Celery Beat — no K8s CronJob/RBAC needed)
    # ------------------------------------------------------------------

    async def list_schedules(
        self, repo: NifiBackupRepository
    ) -> list[dict[str, Any]]:
        """List all NiFi backup schedules configured under this repository."""
        stmt = (
            select(NifiBackupSchedule)
            .where(NifiBackupSchedule.repository_id == repo.id)
            .order_by(NifiBackupSchedule.id.desc())
        )
        schedules = (await self.session.exec(stmt)).all()
        items: list[dict[str, Any]] = []
        for sched in schedules:
            cluster_name = None
            project_name = None
            if sched.platform_id:
                cluster = await self.session.get(NifiPlatform, sched.platform_id)
                if cluster:
                    cluster_name = cluster.name
                    project_name = await self._get_project_name(cluster.project_id)
            items.append(
                {
                    "id": sched.id,
                    "repository_id": sched.repository_id,
                    "name": sched.name,
                    "enabled": sched.enabled,
                    "schedule": sched.schedule,
                    "platform_id": sched.platform_id,
                    "cluster_name": cluster_name,
                    "project_name": project_name,
                    "include_state": bool(sched.include_referenced_services),
                    "retention_policy": sched.retention_policy or repo.retention_policy,
                    "retention_policy_override": sched.retention_policy,
                    "last_run_at": (
                        sched.last_run_at.isoformat() if sched.last_run_at else None
                    ),
                    "last_status": sched.last_status,
                }
            )
        return items

    async def create_schedule(
        self,
        repo: NifiBackupRepository,
        *,
        name: str,
        platform_id: int,
        schedule: str,
        enabled: bool = True,
        include_state: bool = False,
        retention_policy: str | None = None,
    ) -> NifiBackupSchedule:
        """Create a Celery-evaluated NiFi file backup schedule."""
        validate_cron_expression(schedule)
        validated_retention = validate_retention_policy(
            retention_policy, allow_none=True
        )
        cluster = await self._nifi_svc().get(platform_id)
        if not cluster:
            raise ValueError(f"NiFi cluster {platform_id} not found")

        sched = NifiBackupSchedule(
            repository_id=repo.id,
            platform_id=cluster.id,
            name=name.strip(),
            schedule=schedule.strip(),
            enabled=enabled,
            process_group_ids=[],
            include_referenced_services=include_state,
            retention_policy=validated_retention,
        )
        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)
        return sched

    async def update_schedule(
        self,
        repo: NifiBackupRepository,
        schedule_id: int,
        *,
        name: str | None = None,
        schedule: str | None = None,
        enabled: bool | None = None,
        include_state: bool | None = None,
        retention_policy: str | None = None,
    ) -> NifiBackupSchedule:
        """Update an existing NiFi file backup schedule."""
        sched = await self.session.get(NifiBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")

        if name is not None:
            sched.name = name.strip()
        if schedule is not None:
            sched.schedule = validate_cron_expression(schedule)
        if enabled is not None:
            sched.enabled = enabled
        if include_state is not None:
            sched.include_referenced_services = include_state
        if retention_policy is not None:
            sched.retention_policy = validate_retention_policy(
                retention_policy, allow_none=True
            )

        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)
        return sched

    async def delete_schedule(
        self, repo: NifiBackupRepository, schedule_id: int
    ) -> dict[str, Any]:
        """Delete a NiFi file backup schedule."""
        sched = await self.session.get(NifiBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")
        await self.session.delete(sched)
        await self.session.flush()
        return {"status": "deleted", "schedule_id": schedule_id}

    # ------------------------------------------------------------------
    # Backup Records & Direct File Copy Execution
    # ------------------------------------------------------------------

    async def list_records(
        self, repo: NifiBackupRepository
    ) -> list[dict[str, Any]]:
        """List all DB-backed NiFi backup records for a repository, newest first."""
        stmt = (
            select(NifiBackupRecord)
            .where(NifiBackupRecord.repository_id == repo.id)
            .order_by(NifiBackupRecord.id.desc())
        )
        records = (await self.session.exec(stmt)).all()
        return [
            {
                "id": rec.id,
                "repository_id": rec.repository_id,
                "backup_identifier": rec.backup_identifier,
                "source_platform_id": rec.source_platform_id,
                "source_cluster_name": rec.source_cluster_name,
                "source_project_name": rec.source_project_name,
                "trigger_type": rec.trigger_type,
                "status": rec.status,
                "started_at": rec.started_at.isoformat() if rec.started_at else None,
                "completed_at": (
                    rec.completed_at.isoformat() if rec.completed_at else None
                ),
                "error_message": rec.error_message,
                "include_state": bool(rec.include_referenced_services),
                "files": (rec.metadata_json or {}).get("files") or ["flow.json.gz"],
                "size_bytes": (rec.metadata_json or {}).get("size_bytes") or 0,
                "s3_prefix": rec.s3_prefix,
                "sensitive_props_warning": rec.sensitive_props_warning,
                "metadata_json": rec.metadata_json,
            }
            for rec in records
        ]

    async def trigger_backup(
        self,
        repo: NifiBackupRepository,
        *,
        platform_id: int,
        backup_id: str | None = None,
        include_state: bool = False,
        trigger_type: str = "manual",
        retention_policy: str | None = None,
    ) -> NifiBackupRecord:
        """Copy flow.json.gz (and optional state/) from a ready NiFi pod directly to S3."""
        nifi_svc = self._nifi_svc()
        cluster = await nifi_svc.get(platform_id)
        ts_suffix = datetime.now(tz=timezone.utc).strftime("%Y%m%d-%H%M%S")
        prefix_lbl = "sched" if trigger_type == "scheduled" else "manual"
        resolved_backup_id = validate_backup_id(
            backup_id.strip() if backup_id and backup_id.strip() else f"{prefix_lbl}-{ts_suffix}"
        )

        s3_info = await self._resolve_repo_s3(repo)
        kubeconfig = await nifi_svc.kubeconfig(cluster)
        namespace = await nifi_svc._resolve_namespace(cluster)
        project_name = await self._get_project_name(cluster.project_id)
        effective_retention = retention_policy or repo.retention_policy

        a_key = archive_key(s3_info["prefix"], cluster.name, resolved_backup_id)
        m_key = manifest_key(s3_info["prefix"], cluster.name, resolved_backup_id)
        f_prefix = flow_backup_prefix(s3_info["prefix"], cluster.name, resolved_backup_id)

        record = NifiBackupRecord(
            repository_id=repo.id,
            backup_identifier=resolved_backup_id,
            source_platform_id=cluster.id,
            source_cluster_name=cluster.name,
            source_project_name=project_name,
            trigger_type=trigger_type,
            status="running",
            started_at=ts_now(),
            include_referenced_services=include_state,
            s3_prefix=f_prefix,
            sensitive_props_warning=True,
            metadata_json={"namespace": namespace, "method": "file_copy"},
        )
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)

        s3_client = build_s3_client(s3_info["storage"])
        started_iso = record.started_at.isoformat() if record.started_at else ts_now().isoformat()
        logs: list[str] = [
            f"Starting NiFi file backup '{resolved_backup_id}' for cluster '{cluster.name}'"
        ]

        try:
            def _read_and_upload() -> tuple[str, list[str], int, list[str]]:
                k8s_client = _build_k8s_client(kubeconfig)
                core_v1 = client.CoreV1Api(k8s_client)
                pod_name = find_ready_nifi_pod(core_v1, namespace, cluster.name)
                archive_bytes, files = exec_read_nifi_files_in_pod(
                    k8s_client, namespace, pod_name, include_state=include_state
                )
                s3_client.put_object(
                    Bucket=s3_info["bucket"],
                    Key=a_key,
                    Body=archive_bytes,
                    ContentType="application/gzip",
                )
                completed_iso = datetime.now(tz=timezone.utc).isoformat()
                manifest = {
                    "backup_id": resolved_backup_id,
                    "cluster_name": cluster.name,
                    "trigger_type": trigger_type,
                    "status": "completed",
                    "method": "file_copy",
                    "include_state": include_state,
                    "files": files,
                    "size_bytes": len(archive_bytes),
                    "archive_key": a_key,
                    "s3_prefix": f_prefix,
                    "retention_policy": effective_retention,
                    "sensitive_props_warning": True,
                    "started_at": started_iso,
                    "completed_at": completed_iso,
                    "error_message": None,
                }
                s3_client.put_object(
                    Bucket=s3_info["bucket"],
                    Key=m_key,
                    Body=json.dumps(manifest, indent=2).encode("utf-8"),
                    ContentType="application/json",
                )
                pruned: list[str] = []
                if trigger_type == "scheduled":
                    pruned = prune_expired_scheduled_backups(
                        s3_client,
                        s3_info["bucket"],
                        s3_info["prefix"],
                        cluster.name,
                        effective_retention,
                        exclude_backup_id=resolved_backup_id,
                    )
                return pod_name, files, len(archive_bytes), pruned

            pod_name, files, size_bytes, pruned = await asyncio.to_thread(
                _read_and_upload
            )
            logs.append(f"Copied {', '.join(files)} ({size_bytes} bytes) from pod '{pod_name}'")
            logs.append(f"Uploaded archive to s3://{s3_info['bucket']}/{a_key}")
            if pruned:
                logs.append(f"Pruned expired scheduled backups: {', '.join(pruned)}")
            logs.append(f"Backup '{resolved_backup_id}' completed successfully")

            record.status = "completed"
            record.completed_at = ts_now()
            record.sensitive_props_warning = "sensitive_props_key" not in files
            record.metadata_json = {
                "namespace": namespace,
                "method": "file_copy",
                "pod_name": pod_name,
                "files": files,
                "size_bytes": size_bytes,
                "archive_key": a_key,
                "has_sensitive_props_key": "sensitive_props_key" in files,
                "logs": "\n".join(logs),
            }
            flag_modified(record, "metadata_json")
            self.session.add(record)
            await self.session.flush()
            await self.session.refresh(record)
            return record
        except Exception as exc:
            err_msg = str(exc)[:1000]
            logs.append(f"ERROR: Backup failed: {err_msg}")
            record.status = "failed"
            record.completed_at = ts_now()
            record.error_message = err_msg
            record.metadata_json = {
                "namespace": namespace,
                "method": "file_copy",
                "logs": "\n".join(logs),
            }
            flag_modified(record, "metadata_json")
            self.session.add(record)
            await self.session.flush()
            await self.session.refresh(record)
            return record

    async def sync_backups(self, repo: NifiBackupRepository) -> dict[str, Any]:
        """Scan S3 manifests and reconcile NiFi backup records in the database."""
        s3_info = await self._resolve_repo_s3(repo)
        s3_client = build_s3_client(s3_info["storage"])
        manifests = await asyncio.to_thread(
            list_all_repo_nifi_manifests,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
        )

        created = 0
        updated = 0
        for m in manifests:
            bkp_id = str(m.get("backup_id") or "").strip()
            cluster_name = str(m.get("cluster_name") or "").strip()
            if not bkp_id or not cluster_name:
                continue
            stmt = select(NifiBackupRecord).where(
                NifiBackupRecord.repository_id == repo.id,
                NifiBackupRecord.backup_identifier == bkp_id,
                NifiBackupRecord.source_cluster_name == cluster_name,
            )
            existing = (await self.session.exec(stmt)).first()
            norm_status = _normalize_manifest_status(m.get("status"))
            started_dt = _parse_iso_dt(m.get("started_at"))
            completed_dt = _parse_iso_dt(m.get("completed_at"))
            if existing:
                existing.status = norm_status
                existing.s3_prefix = m.get("s3_prefix") or existing.s3_prefix
                existing.error_message = m.get("error_message")
                if started_dt:
                    existing.started_at = started_dt
                if completed_dt:
                    existing.completed_at = completed_dt
                meta = dict(existing.metadata_json or {})
                for k in ("files", "size_bytes", "archive_key", "method"):
                    if k in m:
                        meta[k] = m[k]
                existing.metadata_json = meta
                flag_modified(existing, "metadata_json")
                self.session.add(existing)
                updated += 1
            else:
                cluster = (
                    await self.session.exec(
                        select(NifiPlatform).where(NifiPlatform.name == cluster_name)
                    )
                ).first()
                project_name = (
                    await self._get_project_name(cluster.project_id)
                    if cluster
                    else None
                )
                rec = NifiBackupRecord(
                    repository_id=repo.id,
                    backup_identifier=bkp_id,
                    source_platform_id=cluster.id if cluster else None,
                    source_cluster_name=cluster_name,
                    source_project_name=project_name,
                    trigger_type=(
                        m.get("trigger_type")
                        if m.get("trigger_type") in ("manual", "scheduled", "discovered")
                        else "discovered"
                    ),
                    status=norm_status,
                    started_at=started_dt,
                    completed_at=completed_dt,
                    error_message=m.get("error_message"),
                    include_referenced_services=bool(m.get("include_state", False)),
                    s3_prefix=m.get("s3_prefix"),
                    sensitive_props_warning=bool(m.get("sensitive_props_warning", True)),
                    metadata_json={
                        "method": m.get("method", "file_copy"),
                        "files": m.get("files") or ["flow.json.gz"],
                        "size_bytes": m.get("size_bytes") or 0,
                        "archive_key": m.get("archive_key"),
                    },
                )
                self.session.add(rec)
                created += 1

        await self.session.flush()
        return {"created": created, "updated": updated, "total_manifests": len(manifests)}

    async def delete_backup(
        self, repo: NifiBackupRepository, record_id: int
    ) -> dict[str, Any]:
        """Delete a NiFi backup archive and manifest from S3 and remove its DB record."""
        rec = await self.session.get(NifiBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")

        s3_info = await self._resolve_repo_s3(repo)
        s3_client = build_s3_client(s3_info["storage"])
        s3_res = await asyncio.to_thread(
            delete_s3_nifi_backup_and_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            rec.source_cluster_name,
            rec.backup_identifier,
        )
        await self.session.delete(rec)
        await self.session.flush()
        return {"status": "deleted", "record_id": record_id, **s3_res}

    async def get_backup_logs(
        self, repo: NifiBackupRepository, record_id: int
    ) -> dict[str, Any]:
        """Return stored execution logs for a NiFi file backup record."""
        rec = await self.session.get(NifiBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")
        logs = (rec.metadata_json or {}).get("logs") or ""
        if not logs:
            if rec.error_message:
                logs = f"ERROR: {rec.error_message}"
            else:
                logs = f"Backup '{rec.backup_identifier}' status: {rec.status}"
        return {"backup_identifier": rec.backup_identifier, "logs": logs}

    # ------------------------------------------------------------------
    # Restore (direct file copy into target NiFi pods + rolling restart)
    # ------------------------------------------------------------------

    async def trigger_restore(
        self,
        repo: NifiBackupRepository,
        *,
        record_id: int,
        target_nifi_id: int,
        restore_state: bool = False,
        restart_pods: bool = True,
    ) -> dict[str, Any]:
        """Restore flow.json.gz (and optional state/) from S3 into target NiFi pods."""
        rec = await self.session.get(NifiBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")
        if rec.status != "completed":
            raise ValueError("Only completed backup snapshots can be restored")

        target = await self._nifi_svc().get(target_nifi_id)
        s3_info = await self._resolve_repo_s3(repo)
        kubeconfig = await self._nifi_svc().kubeconfig(target)
        namespace = await self._nifi_svc._resolve_namespace(target)
        a_key = (rec.metadata_json or {}).get("archive_key") or archive_key(
            s3_info["prefix"], rec.source_cluster_name, rec.backup_identifier
        )

        triggered_by = None
        try:
            user = get_current_user()
            if user:
                triggered_by = getattr(user, "username", None) or getattr(user, "email", None)
        except Exception:
            pass

        run = await create_task_run(
            self.session,
            task_type="nifi_restore",
            resource_type="nifi_backup_repo",
            resource_id=repo.id,
            related_resource_type="nifi_platform",
            related_resource_id=target.id,
            resource_name=repo.name,
            operation="restore",
            context={
                "namespace": namespace,
                "record_id": rec.id,
                "backup_identifier": rec.backup_identifier,
                "source_cluster_name": rec.source_cluster_name,
                "target_nifi_id": target.id,
                "target_cluster_name": target.name,
                "restore_state": restore_state,
                "restart_pods": restart_pods,
                "archive_key": a_key,
            },
            triggered_by=triggered_by,
        )

        s3_client = build_s3_client(s3_info["storage"])
        logs: list[str] = [
            f"Restoring '{rec.backup_identifier}' onto NiFi cluster '{target.name}'"
        ]
        try:
            def _download_and_restore() -> tuple[list[str], list[str], str | None]:
                obj = s3_client.get_object(Bucket=s3_info["bucket"], Key=a_key)
                archive_bytes = obj["Body"].read()
                backed_up_key = extract_sensitive_props_key_from_archive(archive_bytes)
                k8s_client = _build_k8s_client(kubeconfig)
                core_v1 = client.CoreV1Api(k8s_client)
                pods = find_all_nifi_pods(core_v1, namespace, target.name)
                restored_files: list[str] = []
                for pod_name in pods:
                    restored_files = exec_restore_nifi_files_in_pod(
                        k8s_client,
                        namespace,
                        pod_name,
                        archive_bytes,
                        restore_state=restore_state,
                    )
                return pods, restored_files, backed_up_key

            pods, restored_files, backed_up_key = await asyncio.to_thread(
                _download_and_restore
            )
            logs.append(f"Restored {', '.join(restored_files)} into pod(s): {', '.join(pods)}")

            if backed_up_key:
                target.sensitive_props_key = encrypt_password(backed_up_key)
                self.session.add(target)
                await self.session.flush()
                logs.append("Restored nifi.sensitive.props.key onto target NiFi cluster config (encrypted)")
                nifi_svc = self._nifi_svc()
                target_state = await nifi_svc.platform_state(target)
                if target_state and target_state.active:
                    await nifi_svc.deploy(target)
                    logs.append("Re-applied target NiFi ArgoCD manifest so nifi.sensitive.props.key persists")

            if restart_pods:
                def _restart() -> None:
                    k8s_client = _build_k8s_client(kubeconfig)
                    core_v1 = client.CoreV1Api(k8s_client)
                    for pod_name in pods:
                        core_v1.delete_namespaced_pod(name=pod_name, namespace=namespace)

                await asyncio.to_thread(_restart)
                logs.append("Triggered pod restart so NiFi reloads flow.json.gz")
            logs.append("Restore completed successfully")

            run.status = "completed"
            run.completed_at = ts_now()
            run.updated_at = ts_now()
            ctx = dict(run.context or {})
            ctx["logs"] = "\n".join(logs)
            ctx["restored_pods"] = pods
            ctx["restored_files"] = restored_files
            run.context = deepcopy(ctx)
            flag_modified(run, "context")
            self.session.add(run)
            await self.session.flush()
        except Exception as exc:
            err_msg = str(exc)[:1000]
            logs.append(f"ERROR: Restore failed: {err_msg}")
            run.status = "failed"
            run.error = err_msg
            run.completed_at = ts_now()
            run.updated_at = ts_now()
            ctx = dict(run.context or {})
            ctx["logs"] = "\n".join(logs)
            run.context = deepcopy(ctx)
            flag_modified(run, "context")
            self.session.add(run)
            await self.session.flush()

        return {
            "task_run_id": run.id,
            "status": run.status,
            "error": run.error,
            "target_cluster_name": target.name,
        }

    async def list_restores(self, repo: NifiBackupRepository) -> list[dict[str, Any]]:
        """List NiFi restore history entries tracked via BackgroundTaskRun."""
        stmt = (
            select(BackgroundTaskRun)
            .where(
                BackgroundTaskRun.task_type == "nifi_restore",
                BackgroundTaskRun.resource_type == "nifi_backup_repo",
                BackgroundTaskRun.resource_id == repo.id,
            )
            .order_by(BackgroundTaskRun.id.desc())
        )
        runs = (await self.session.exec(stmt)).all()
        return [
            {
                "id": run.id,
                "status": run.status,
                "error": run.error,
                "triggered_by": run.triggered_by,
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "completed_at": (
                    run.completed_at.isoformat() if run.completed_at else None
                ),
                **(run.context or {}),
            }
            for run in runs
        ]

    async def get_restore_logs(
        self, repo: NifiBackupRepository, task_run_id: int
    ) -> dict[str, Any]:
        """Return stored execution logs for a NiFi restore task run."""
        run = await self.session.get(BackgroundTaskRun, task_run_id)
        if (
            not run
            or run.task_type != "nifi_restore"
            or run.resource_type != "nifi_backup_repo"
            or run.resource_id != repo.id
        ):
            raise FileNotFoundError(f"Restore task run {task_run_id} not found")
        ctx = run.context or {}
        logs = ctx.get("logs") or run.error or f"Restore status: {run.status}"
        return {"backup_identifier": ctx.get("backup_identifier"), "logs": logs}
