# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import re
import tempfile
from typing import Any

from kubernetes import client, config
from sqlmodel import select

from citadel.backup_service.base import (
    BackupServiceBase,
    parse_s3_uri,
    validate_cron_expression,
)
from citadel.backup_service.doris.backup_helpers import build_s3_client
from citadel.fw.exc import FieldValidationError
from citadel.fw.model import ts_now
from citadel.fw.service import Service
from citadel.platform_service.pgsql.model import PgSqlPlatform
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.service.project.model import Project
from citadel.service.s3_storage.service import S3StorageService

from . import permission
from .model import PgSqlBackupRecord, PgSqlBackupRepository, PgSqlBackupSchedule

logger = logging.getLogger(__name__)


def cluster_s3_key(cluster_name: str, cluster_uuid: Any) -> str:
    """Return the unique S3 sub-path key combining cluster name and UUID."""
    return f"{cluster_name}-{cluster_uuid}"


def parse_cnpg_wal_s3_key(key: str, base_prefix: str = "") -> dict[str, Any] | None:
    """Parse a UUID-scoped CNPG Barman S3 WAL key into cluster, timeline, and filename metadata."""
    clean_base = (base_prefix or "").strip("/")
    rel = key.lstrip("/")
    if clean_base:
        prefix = f"{clean_base}/"
        if not rel.startswith(prefix):
            return None
        rel = rel[len(prefix) :]
    parts = [p for p in rel.split("/") if p]
    # UUID-scoped layout: <name>-<uuid>/<name>/wals/<dir_or_timeline>/<wal_file>
    if len(parts) < 4 or parts[2] != "wals":
        return None
    s3_key_prefix = parts[0]
    cluster_name = parts[1]
    wal_file = parts[-1]
    timeline = parts[3] if len(parts) >= 5 else None
    if timeline is None and re.match(r"^[0-9A-Fa-f]{24}", wal_file):
        timeline = wal_file[:8]
    return {
        "cluster_s3_key": s3_key_prefix,
        "source_cluster_name": cluster_name,
        "timeline": timeline,
        "wal_file": wal_file,
        "key": key,
    }


def _parse_iso_dt(value: Any) -> datetime | None:
    """Parse an ISO8601/RFC3339 timestamp string into a timezone-aware datetime."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_cnpg_phase(phase: str | None) -> str:
    """Map CNPG Backup CR status.phase values to BackupRecordBase status literals."""
    normalized = (phase or "pending").strip().lower()
    if normalized == "completed":
        return "completed"
    if normalized in ("running", "started"):
        return "running"
    if normalized in ("failed", "walarchivingfailing"):
        return "failed"
    return "pending"


def scheduled_backup_cr_name(cluster_name: str, schedule_id: int) -> str:
    """Build a deterministic Kubernetes DNS-safe name for a CNPG ScheduledBackup CR."""
    safe_cluster = re.sub(r"[^a-z0-9-]", "-", (cluster_name or "pg").lower()).strip("-")
    suffix = f"-sched-{schedule_id}"
    max_prefix = max(1, 63 - len(suffix))
    return f"{safe_cluster[:max_prefix].rstrip('-')}{suffix}"


def _build_k8s_client(kubeconfig: str | None) -> client.ApiClient:
    """Construct a Kubernetes ApiClient from kubeconfig YAML or in-cluster config."""
    if kubeconfig is None:
        config.load_incluster_config()
        return client.ApiClient()
    with tempfile.NamedTemporaryFile(mode="w") as kf:
        kf.write(kubeconfig)
        kf.flush()
        return config.new_client_from_config(config_file=kf.name)


class PgSqlBackupService(Service[PgSqlBackupRepository], BackupServiceBase):
    """Global service managing PostgreSQL backup repositories, schedules, backups, and restores."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[PgSqlBackupRepository]:
        """Return the SQLModel class for PostgreSQL backup repositories."""
        return PgSqlBackupRepository

    @classmethod
    def service_path(cls) -> str:
        """Return the API route prefix for PostgreSQL backup repositories."""
        return "/backup/pgsql"

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets for PostgreSQL backup repositories."""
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
                "description": "S3 bucket and prefix used to store CNPG backups and WAL archives.",
                "order": 1,
                "fields": ["s3_storage_id", "backup_destination"],
            },
            {
                "id": "policy",
                "label": "Policy",
                "description": "Retention policy and server-side encryption settings.",
                "order": 2,
                "fields": ["retention_policy", "encryption"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widget metadata for PostgreSQL backup repository fields."""
        base = cls.base_widgets()
        base.update(
            {
                "retention_policy": {
                    "order": 20,
                    "label": "Retention Policy",
                    "fieldset": "policy",
                    "placeholder": "30d",
                },
                "encryption": {
                    "order": 21,
                    "label": "Encryption",
                    "type": "select",
                    "fieldset": "policy",
                    "options": [
                        {"label": "None", "value": ""},
                        {"label": "AES256", "value": "AES256"},
                        {"label": "AWS KMS", "value": "aws:kms"},
                    ],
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

    async def create(self, data: PgSqlBackupRepository) -> PgSqlBackupRepository:
        """Create a new PostgreSQL backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().create(data)

    async def update(
        self, model_id: int, data: PgSqlBackupRepository
    ) -> PgSqlBackupRepository:
        """Update an existing PostgreSQL backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().update(model_id, data)

    def _pgsql_svc(self) -> PgSqlPlatformService:
        """Instantiate PgSqlPlatformService sharing the current request and DB session."""
        return PgSqlPlatformService(self.request, self.session)

    async def _get_project_name(self, project_id: int | None) -> str | None:
        """Resolve a project's display name or slug by ID."""
        if not project_id:
            return None
        proj = await self.session.get(Project, project_id)
        return (proj.title or proj.name) if proj else None

    async def _get_linked_cluster(
        self, repo: PgSqlBackupRepository, platform_id: int
    ) -> PgSqlPlatform:
        """Fetch a PgSqlPlatform cluster and verify it is linked to this repository."""
        pgsql_svc = self._pgsql_svc()
        cluster = await pgsql_svc.get(platform_id)
        if cluster.is_replica:
            raise ValueError(
                "Cannot configure backups on a DR replica cluster before promotion."
            )
        if cluster.backup_repository_id != repo.id:
            raise ValueError(
                f"PostgreSQL cluster '{cluster.name}' is not linked to repository '{repo.name}'. "
                "Update the cluster's Backup Repository setting first."
            )
        return cluster

    async def list_linked_clusters(
        self, repo: PgSqlBackupRepository
    ) -> list[dict[str, Any]]:
        """List all PgSqlPlatform clusters linked to this backup repository."""
        stmt = select(PgSqlPlatform).where(
            PgSqlPlatform.backup_repository_id == repo.id
        )
        res = await self.session.exec(stmt)
        clusters = res.all()
        output: list[dict[str, Any]] = []
        for cluster in clusters:
            proj_name = await self._get_project_name(cluster.project_id)
            output.append(
                {
                    "id": cluster.id,
                    "name": cluster.name,
                    "title": cluster.title,
                    "project_id": cluster.project_id,
                    "project_name": proj_name,
                    "is_replica": cluster.is_replica,
                    "is_stopped": cluster.is_stopped,
                }
            )
        return output

    async def list_schedules(
        self, repo: PgSqlBackupRepository
    ) -> list[dict[str, Any]]:
        """List all backup schedules defined under this repository."""
        stmt = (
            select(PgSqlBackupSchedule)
            .where(PgSqlBackupSchedule.repository_id == repo.id)
            .order_by(PgSqlBackupSchedule.id.desc())
        )
        res = await self.session.exec(stmt)
        schedules = res.all()
        items: list[dict[str, Any]] = []
        for sched in schedules:
            cluster_name = None
            project_name = None
            if sched.platform_id:
                cluster = await self.session.get(PgSqlPlatform, sched.platform_id)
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
                    "backup_owner_reference": sched.backup_owner_reference,
                    "last_run_at": sched.last_run_at.isoformat()
                    if sched.last_run_at
                    else None,
                    "last_status": sched.last_status,
                }
            )
        return items

    async def _apply_scheduled_backup_cr(
        self,
        cluster: PgSqlPlatform,
        sched: PgSqlBackupSchedule,
    ) -> None:
        """Create or update the CNPG ScheduledBackup CR for a schedule."""
        pgsql_svc = self._pgsql_svc()
        kubeconfig = await pgsql_svc.kubeconfig(cluster)
        namespace = await pgsql_svc._resolve_namespace(cluster)
        cr_name = scheduled_backup_cr_name(cluster.name, sched.id)
        body = {
            "apiVersion": "postgresql.cnpg.io/v1",
            "kind": "ScheduledBackup",
            "metadata": {
                "name": cr_name,
                "namespace": namespace,
                "labels": {
                    "manager": "citadel",
                    "citadel.dataxera.com/backup-repo-id": str(sched.repository_id),
                    "citadel.dataxera.com/backup-schedule-id": str(sched.id),
                },
            },
            "spec": {
                "schedule": sched.schedule,
                "suspend": not sched.enabled,
                "backupOwnerReference": sched.backup_owner_reference,
                "method": "barmanObjectStore",
                "cluster": {"name": cluster.name},
            },
        }

        def _upsert() -> None:
            k8s_client = _build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                existing = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="scheduledbackups",
                    name=cr_name,
                )
                body["metadata"]["resourceVersion"] = existing["metadata"][
                    "resourceVersion"
                ]
                custom_api.replace_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="scheduledbackups",
                    name=cr_name,
                    body=body,
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    custom_api.create_namespaced_custom_object(
                        group="postgresql.cnpg.io",
                        version="v1",
                        namespace=namespace,
                        plural="scheduledbackups",
                        body=body,
                    )
                else:
                    raise RuntimeError(
                        f"Failed to reconcile ScheduledBackup CR '{cr_name}': {exc.reason}"
                    ) from exc

        await asyncio.to_thread(_upsert)

    async def _delete_scheduled_backup_cr(
        self, cluster: PgSqlPlatform, schedule_id: int
    ) -> None:
        """Delete the CNPG ScheduledBackup CR for a schedule if it exists."""
        pgsql_svc = self._pgsql_svc()
        kubeconfig = await pgsql_svc.kubeconfig(cluster)
        namespace = await pgsql_svc._resolve_namespace(cluster)
        cr_name = scheduled_backup_cr_name(cluster.name, schedule_id)

        def _delete() -> None:
            k8s_client = _build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                custom_api.delete_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="scheduledbackups",
                    name=cr_name,
                )
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise RuntimeError(
                        f"Failed to delete ScheduledBackup CR '{cr_name}': {exc.reason}"
                    ) from exc

        await asyncio.to_thread(_delete)

    async def create_schedule(
        self,
        repo: PgSqlBackupRepository,
        *,
        name: str,
        platform_id: int,
        schedule: str,
        enabled: bool = True,
        backup_owner_reference: str = "self",
    ) -> PgSqlBackupSchedule:
        """Create a backup schedule row and reconcile its CNPG ScheduledBackup CR."""
        validate_cron_expression(schedule)
        cluster = await self._get_linked_cluster(repo, platform_id)

        sched = PgSqlBackupSchedule(
            repository_id=repo.id,
            platform_id=cluster.id,
            name=name.strip(),
            schedule=schedule.strip(),
            enabled=enabled,
            backup_owner_reference=backup_owner_reference,
        )
        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)

        await self._apply_scheduled_backup_cr(cluster, sched)
        return sched

    async def update_schedule(
        self,
        repo: PgSqlBackupRepository,
        schedule_id: int,
        *,
        name: str | None = None,
        schedule: str | None = None,
        enabled: bool | None = None,
        backup_owner_reference: str | None = None,
    ) -> PgSqlBackupSchedule:
        """Update an existing backup schedule and reconcile its CNPG ScheduledBackup CR."""
        sched = await self.session.get(PgSqlBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")

        if name is not None:
            sched.name = name.strip()
        if schedule is not None:
            sched.schedule = validate_cron_expression(schedule)
        if enabled is not None:
            sched.enabled = enabled
        if backup_owner_reference is not None:
            sched.backup_owner_reference = backup_owner_reference

        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)

        if sched.platform_id:
            cluster = await self.session.get(PgSqlPlatform, sched.platform_id)
            if cluster and cluster.backup_repository_id == repo.id:
                await self._apply_scheduled_backup_cr(cluster, sched)
        return sched

    async def delete_schedule(
        self, repo: PgSqlBackupRepository, schedule_id: int
    ) -> dict[str, Any]:
        """Delete a backup schedule and remove its CNPG ScheduledBackup CR."""
        sched = await self.session.get(PgSqlBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")

        if sched.platform_id:
            cluster = await self.session.get(PgSqlPlatform, sched.platform_id)
            if cluster:
                try:
                    await self._delete_scheduled_backup_cr(cluster, sched.id)
                except Exception as exc:
                    logger.warning(
                        "Failed to delete ScheduledBackup CR for schedule %s: %s",
                        sched.id,
                        exc,
                    )

        await self.session.delete(sched)
        await self.session.flush()
        return {"status": "deleted", "schedule_id": schedule_id}

    async def list_records(
        self,
        repo: PgSqlBackupRepository,
        *,
        source_cluster: str | None = None,
    ) -> list[dict[str, Any]]:
        """List all DB-backed PostgreSQL backup records for a repository, newest first."""
        stmt = select(PgSqlBackupRecord).where(
            PgSqlBackupRecord.repository_id == repo.id
        )
        if source_cluster and source_cluster.strip():
            stmt = stmt.where(
                PgSqlBackupRecord.source_cluster_name == source_cluster.strip()
            )
        stmt = stmt.order_by(PgSqlBackupRecord.id.desc())
        res = await self.session.exec(stmt)
        records = res.all()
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
                "completed_at": rec.completed_at.isoformat()
                if rec.completed_at
                else None,
                "error_message": rec.error_message,
                "cnpg_backup_id": rec.cnpg_backup_id,
                "begin_wal": rec.begin_wal,
                "end_wal": rec.end_wal,
                "first_recoverability_point": rec.first_recoverability_point.isoformat()
                if rec.first_recoverability_point
                else None,
                "last_recoverability_point": rec.last_recoverability_point.isoformat()
                if rec.last_recoverability_point
                else None,
                "metadata_json": rec.metadata_json,
            }
            for rec in records
        ]

    async def list_wal_backups(
        self,
        repo: PgSqlBackupRepository,
        *,
        source_cluster: str | None = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        """List continuous CNPG Barman WAL segments stored in the repository's S3 bucket."""
        s3_svc = S3StorageService(self.request, self.session)
        s3_storage = await s3_svc.get(repo.s3_storage_id)
        if not s3_storage:
            raise ValueError(f"S3 storage {repo.s3_storage_id} not found")

        bucket, base_prefix = parse_s3_uri(repo.backup_destination)
        clean_filter = source_cluster.strip() if source_cluster and source_cluster.strip() else None
        effective_limit = max(1, min(int(limit or 500), 2000))
        scan_prefix = f"{base_prefix}/" if base_prefix else ""

        s3_client = build_s3_client(s3_storage)

        def _scan() -> dict[str, Any]:
            paginator = s3_client.get_paginator("list_objects_v2")
            items: list[dict[str, Any]] = []
            clusters_set: set[str] = set()
            wal_stats: dict[str, dict[str, Any]] = {}
            for page in paginator.paginate(Bucket=bucket, Prefix=scan_prefix):
                for obj in page.get("Contents", []) or []:
                    key = obj.get("Key", "")
                    parsed = parse_cnpg_wal_s3_key(key, base_prefix)
                    if not parsed:
                        continue
                    c_name = parsed["source_cluster_name"]
                    c_key = parsed["cluster_s3_key"]
                    clusters_set.add(c_name)
                    if clean_filter and c_name != clean_filter:
                        continue
                    lm = obj.get("LastModified")
                    lm_iso = (
                        lm.astimezone(timezone.utc).isoformat()
                        if isinstance(lm, datetime)
                        else None
                    )
                    size = int(obj.get("Size") or 0)
                    stat = wal_stats.setdefault(
                        c_key,
                        {
                            "source_cluster_name": c_name,
                            "cluster_s3_key": c_key,
                            "wal_count": 0,
                            "total_size_bytes": 0,
                            "latest_wal_at": None,
                            "timelines": set(),
                        },
                    )
                    stat["wal_count"] += 1
                    stat["total_size_bytes"] += size
                    if lm_iso and (
                        stat["latest_wal_at"] is None
                        or lm_iso > stat["latest_wal_at"]
                    ):
                        stat["latest_wal_at"] = lm_iso
                    if parsed.get("timeline"):
                        stat["timelines"].add(parsed["timeline"])
                    items.append(
                        {
                            **parsed,
                            "size_bytes": size,
                            "last_modified": lm_iso,
                        }
                    )
            items.sort(key=lambda x: str(x.get("last_modified") or ""), reverse=True)
            total = len(items)
            return {
                "items": items[:effective_limit],
                "total": total,
                "truncated": total > effective_limit,
                "clusters": sorted(clusters_set),
                "wal_stats": wal_stats,
            }

        data = await asyncio.to_thread(_scan)
        wal_stats = data.pop("wal_stats", {})

        # Resolve earliest completed base backup per cluster_s3_key (UUID-scoped)
        rec_stmt = select(PgSqlBackupRecord).where(
            PgSqlBackupRecord.repository_id == repo.id,
            PgSqlBackupRecord.status == "completed",
        )
        if clean_filter:
            rec_stmt = rec_stmt.where(
                PgSqlBackupRecord.source_cluster_name == clean_filter
            )
        completed_records = (await self.session.exec(rec_stmt)).all()
        earliest_by_key: dict[str, tuple[str, datetime]] = {}
        for rec in completed_records:
            meta = rec.metadata_json or {}
            c_key = meta.get("cluster_s3_key") or rec.source_cluster_name
            anchor = rec.first_recoverability_point or rec.completed_at or rec.started_at
            if not anchor:
                continue
            anchor_utc = anchor if anchor.tzinfo else anchor.replace(tzinfo=timezone.utc)
            prev = earliest_by_key.get(c_key)
            if prev is None or anchor_utc < prev[1]:
                earliest_by_key[c_key] = (rec.source_cluster_name, anchor_utc)

        linked_stmt = select(PgSqlPlatform).where(
            PgSqlPlatform.backup_repository_id == repo.id
        )
        linked_clusters = (await self.session.exec(linked_stmt)).all()
        linked_names = {c.name for c in linked_clusters}
        all_clusters = sorted(
            set(data["clusters"])
            | {name for name, _ in earliest_by_key.values()}
            | linked_names
        )
        data["clusters"] = all_clusters

        all_keys: set[str] = set(wal_stats.keys()) | set(earliest_by_key.keys())
        for c in linked_clusters:
            if not clean_filter or c.name == clean_filter:
                all_keys.add(cluster_s3_key(c.name, c.uuid))

        recovery_windows: list[dict[str, Any]] = []
        for c_key in sorted(all_keys):
            stat = wal_stats.get(c_key) or {}
            earliest_entry = earliest_by_key.get(c_key)
            c_name = (
                stat.get("source_cluster_name")
                or (earliest_entry[0] if earliest_entry else None)
                or next(
                    (
                        c.name
                        for c in linked_clusters
                        if cluster_s3_key(c.name, c.uuid) == c_key
                    ),
                    c_key,
                )
            )
            earliest = earliest_entry[1] if earliest_entry else None
            recovery_windows.append(
                {
                    "cluster_s3_key": c_key,
                    "source_cluster_name": c_name,
                    "earliest_backup_at": earliest.isoformat() if earliest else None,
                    "latest_wal_at": stat.get("latest_wal_at"),
                    "wal_count": int(stat.get("wal_count") or 0),
                    "total_size_bytes": int(stat.get("total_size_bytes") or 0),
                    "timelines": sorted(stat.get("timelines") or []),
                    "has_base_backup": earliest is not None,
                }
            )
        data["recovery_windows"] = recovery_windows
        return data

    async def trigger_backup(
        self,
        repo: PgSqlBackupRepository,
        *,
        platform_id: int,
        backup_name: str | None = None,
    ) -> PgSqlBackupRecord:
        """Create an on-demand CNPG Backup CR and record it in the repository DB table."""
        cluster = await self._get_linked_cluster(repo, platform_id)
        pgsql_svc = self._pgsql_svc()
        kubeconfig = await pgsql_svc.kubeconfig(cluster)
        namespace = await pgsql_svc._resolve_namespace(cluster)

        name = (
            backup_name.strip()
            if backup_name and backup_name.strip()
            else f"backup-{datetime.now(tz=timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )

        def _create() -> None:
            k8s_client = _build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            backup_body = {
                "apiVersion": "postgresql.cnpg.io/v1",
                "kind": "Backup",
                "metadata": {
                    "name": name,
                    "namespace": namespace,
                    "labels": {
                        "manager": "citadel",
                        "citadel.dataxera.com/backup-repo-id": str(repo.id),
                    },
                },
                "spec": {
                    "method": "barmanObjectStore",
                    "cluster": {"name": cluster.name},
                },
            }
            try:
                custom_api.create_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                    body=backup_body,
                )
            except client.exceptions.ApiException as exc:
                raise RuntimeError(f"Failed to trigger backup: {exc.reason}") from exc

        await asyncio.to_thread(_create)

        project_name = await self._get_project_name(cluster.project_id)
        record = PgSqlBackupRecord(
            repository_id=repo.id,
            backup_identifier=name,
            source_platform_id=cluster.id,
            source_cluster_name=cluster.name,
            source_project_name=project_name,
            trigger_type="manual",
            status="pending",
            started_at=ts_now(),
            metadata_json={"cluster_s3_key": cluster_s3_key(cluster.name, cluster.uuid)},
        )
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)
        return record

    async def sync_backups(self, repo: PgSqlBackupRepository) -> dict[str, Any]:
        """Scan CNPG Backup CRs across all linked clusters and upsert DB backup records."""
        stmt = select(PgSqlPlatform).where(
            PgSqlPlatform.backup_repository_id == repo.id
        )
        res = await self.session.exec(stmt)
        clusters = res.all()
        pgsql_svc = self._pgsql_svc()

        created_count = 0
        updated_count = 0
        errors: list[str] = []

        for cluster in clusters:
            project_name = await self._get_project_name(cluster.project_id)
            try:
                kubeconfig = await pgsql_svc.kubeconfig(cluster)
                namespace = await pgsql_svc._resolve_namespace(cluster)

                def _list_crs(
                    kc: str | None = kubeconfig,
                    ns: str = namespace,
                    c_name: str = cluster.name,
                ) -> list[dict[str, Any]]:
                    k8s_client = _build_k8s_client(kc)
                    custom_api = client.CustomObjectsApi(k8s_client)
                    resp = custom_api.list_namespaced_custom_object(
                        group="postgresql.cnpg.io",
                        version="v1",
                        namespace=ns,
                        plural="backups",
                    )
                    out = []
                    for item in resp.get("items") or []:
                        spec = item.get("spec") or {}
                        if (spec.get("cluster") or {}).get("name") == c_name:
                            out.append(item)
                    return out

                cr_items = await asyncio.to_thread(_list_crs)
            except Exception as exc:
                msg = f"Failed to sync backups for cluster '{cluster.name}': {exc}"
                logger.warning(msg)
                errors.append(msg)
                continue

            for item in cr_items:
                meta = item.get("metadata") or {}
                status = item.get("status") or {}
                labels = meta.get("labels") or {}
                bkp_name = meta.get("name")
                if not bkp_name:
                    continue

                rec_stmt = select(PgSqlBackupRecord).where(
                    PgSqlBackupRecord.repository_id == repo.id,
                    PgSqlBackupRecord.backup_identifier == bkp_name,
                    PgSqlBackupRecord.source_platform_id == cluster.id,
                )
                rec_res = await self.session.exec(rec_stmt)
                existing = rec_res.first()
                s3_key_val = cluster_s3_key(cluster.name, cluster.uuid)

                mapped_status = _normalize_cnpg_phase(status.get("phase"))
                started_at = _parse_iso_dt(status.get("startedAt")) or _parse_iso_dt(
                    meta.get("creationTimestamp")
                )
                completed_at = _parse_iso_dt(status.get("stoppedAt"))
                cnpg_backup_id = status.get("backupId")
                error_msg = status.get("error")
                trigger_type = (
                    "scheduled"
                    if labels.get("citadel.dataxera.com/backup-schedule-id")
                    or "cnpg.io/scheduledBackup" in labels
                    else "discovered"
                )

                if existing:
                    existing.status = mapped_status
                    existing.started_at = started_at or existing.started_at
                    existing.completed_at = completed_at or existing.completed_at
                    existing.cnpg_backup_id = cnpg_backup_id or existing.cnpg_backup_id
                    existing.begin_wal = status.get("beginWal") or existing.begin_wal
                    existing.end_wal = status.get("endWal") or existing.end_wal
                    existing.error_message = error_msg
                    existing.first_recoverability_point = _parse_iso_dt(
                        status.get("firstRecoverabilityPoint")
                    )
                    existing.last_recoverability_point = _parse_iso_dt(
                        status.get("lastRecoverabilityPoint")
                    )
                    meta_copy = dict(existing.metadata_json or {})
                    meta_copy["cluster_s3_key"] = s3_key_val
                    existing.metadata_json = meta_copy
                    self.session.add(existing)
                    updated_count += 1
                else:
                    new_rec = PgSqlBackupRecord(
                        repository_id=repo.id,
                        backup_identifier=bkp_name,
                        source_platform_id=cluster.id,
                        source_cluster_name=cluster.name,
                        source_project_name=project_name,
                        trigger_type=trigger_type,
                        status=mapped_status,
                        started_at=started_at,
                        completed_at=completed_at,
                        error_message=error_msg,
                        cnpg_backup_id=cnpg_backup_id,
                        begin_wal=status.get("beginWal"),
                        end_wal=status.get("endWal"),
                        first_recoverability_point=_parse_iso_dt(
                            status.get("firstRecoverabilityPoint")
                        ),
                        last_recoverability_point=_parse_iso_dt(
                            status.get("lastRecoverabilityPoint")
                        ),
                        metadata_json={"cluster_s3_key": s3_key_val},
                    )
                    self.session.add(new_rec)
                    created_count += 1

        await self.session.flush()
        return {
            "status": "synced",
            "created": created_count,
            "updated": updated_count,
            "errors": errors,
        }

    async def delete_backup(
        self, repo: PgSqlBackupRepository, record_id: int
    ) -> dict[str, Any]:
        """Delete a CNPG Backup CR (if its source cluster still exists) and remove the DB record."""
        rec = await self.session.get(PgSqlBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")

        if rec.source_platform_id:
            cluster = await self.session.get(PgSqlPlatform, rec.source_platform_id)
            if cluster:
                pgsql_svc = self._pgsql_svc()
                try:
                    kubeconfig = await pgsql_svc.kubeconfig(cluster)
                    namespace = await pgsql_svc._resolve_namespace(cluster)

                    def _del() -> None:
                        k8s_client = _build_k8s_client(kubeconfig)
                        custom_api = client.CustomObjectsApi(k8s_client)
                        try:
                            custom_api.delete_namespaced_custom_object(
                                group="postgresql.cnpg.io",
                                version="v1",
                                namespace=namespace,
                                plural="backups",
                                name=rec.backup_identifier,
                            )
                        except client.exceptions.ApiException as exc:
                            if exc.status != 404:
                                raise

                    await asyncio.to_thread(_del)
                except Exception as exc:
                    logger.warning(
                        "Failed to delete CNPG Backup CR '%s': %s",
                        rec.backup_identifier,
                        exc,
                    )

        await self.session.delete(rec)
        await self.session.flush()
        return {"status": "deleted", "record_id": record_id}

    async def restore_backup(
        self,
        repo: PgSqlBackupRepository,
        *,
        record_id: int | None = None,
        source_cluster_name: str | None = None,
        cluster_s3_key_override: str | None = None,
        backup_id: str | None = None,
        target_name: str,
        target_title: str | None = None,
        target_project_id: int,
        target_time: str | None = None,
        instances: int = 3,
        storage_size: str = "5Gi",
        deploy: bool = True,
    ) -> PgSqlPlatform:
        """Provision a new PgSqlPlatform cluster restored from a backup record in this repository."""
        clean_target_name = target_name.strip()
        if not clean_target_name:
            raise ValueError("Target cluster name is required.")
        if len(clean_target_name) > 32:
            raise ValueError("Target cluster name cannot be longer than 32 characters.")

        resolved_source_cluster = source_cluster_name
        resolved_backup_id = backup_id
        resolved_s3_key: str | None = cluster_s3_key_override
        source_model: PgSqlPlatform | None = None

        if record_id is not None:
            rec = await self.session.get(PgSqlBackupRecord, record_id)
            if not rec or rec.repository_id != repo.id:
                raise FileNotFoundError(f"Backup record {record_id} not found")
            resolved_source_cluster = rec.source_cluster_name
            resolved_backup_id = resolved_backup_id or rec.cnpg_backup_id
            resolved_s3_key = (rec.metadata_json or {}).get("cluster_s3_key")
            if rec.source_platform_id:
                source_model = await self.session.get(
                    PgSqlPlatform, rec.source_platform_id
                )

        if not resolved_source_cluster:
            raise ValueError("Source cluster name is required for restore.")

        if not resolved_s3_key and source_model is not None:
            resolved_s3_key = cluster_s3_key(source_model.name, source_model.uuid)
        if not resolved_s3_key:
            resolved_s3_key = resolved_source_cluster

        restore_dest = f"{repo.backup_destination.rstrip('/')}/{resolved_s3_key}"

        new_cluster = PgSqlPlatform(
            project_id=target_project_id,
            name=clean_target_name,
            title=target_title or f"{resolved_source_cluster} (Restored)",
            description=f"Restored from repository '{repo.name}' ({resolved_source_cluster})",
            instances=instances,
            storage_size=storage_size,
            cpu_request=source_model.cpu_request if source_model else 0.5,
            cpu_limit=source_model.cpu_limit if source_model else 1.0,
            mem_request=source_model.mem_request if source_model else 2.0,
            mem_limit=source_model.mem_limit if source_model else 2.0,
            backup_repository_id=repo.id,
            restore_source_cluster=resolved_source_cluster,
            restore_backup_destination=restore_dest,
            restore_s3_storage_id=repo.s3_storage_id,
            restore_backup_id=resolved_backup_id,
            restore_target_time=target_time,
        )

        pgsql_svc = self._pgsql_svc()
        created = await pgsql_svc.create(new_cluster)
        if deploy:
            await pgsql_svc.deploy(created)
        return created
