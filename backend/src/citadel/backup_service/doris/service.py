# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import re
from typing import Any

from kubernetes import client
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select

from citadel.backup_service.base import (
    BackupServiceBase,
    parse_s3_uri,
    validate_cron_expression,
)
from citadel.celery_app import app as celery_app
from citadel.config import settings
from citadel.fw.auth import get_current_user
from citadel.fw.exc import FieldValidationError
from citadel.fw.model import ts_now
from citadel.fw.service import Service
from citadel.platform_service.doris.model import DorisPlatform
from citadel.platform_service.doris.service import (
    DorisPlatformService,
    _decrypt_or_raw,
    build_doris_restore_state,
)
from citadel.service.project.model import Project
from citadel.service.s3_storage.service import S3StorageService
from citadel.tasks.tracker import create_task_run

from . import permission
from .backup_helpers import (
    SYSTEM_DATABASES,
    build_doris_backup_script,
    build_s3_client,
    delete_s3_backup_and_manifest,
    get_s3_manifest,
    list_all_repo_s3_manifests,
    repository_name_for,
    sanitize_log_text,
    should_use_path_style,
    validate_backup_id,
    validate_identifier,
    validate_job_name,
)
from .model import (
    DorisBackupRecord,
    DorisBackupRepository,
    DorisBackupSchedule,
    validate_database_list,
)

logger = logging.getLogger(__name__)

DORIS_BACKUP_CLUSTER_LABEL = "citadel.dataxera.com/doris-backup-cluster"
DORIS_BACKUP_TRIGGER_LABEL = "citadel.dataxera.com/doris-backup-trigger"
DORIS_BACKUP_REPO_LABEL = "citadel.dataxera.com/doris-backup-repo-id"
DORIS_BACKUP_SCHED_LABEL = "citadel.dataxera.com/doris-backup-schedule-id"
DORIS_BACKUP_ID_ANNOTATION = "citadel.dataxera.com/doris-backup-id"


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


def _schedule_resource_names(schedule_id: int) -> tuple[str, str, str]:
    """Return deterministic K8s resource names (cronjob, secret, configmap) for a schedule."""
    base = f"doris-bkp-sched-{schedule_id}"
    return base, f"{base}-secret", f"{base}-scripts"


def _normalize_manifest_status(status: str | None) -> str:
    """Map Doris backup manifest status values to BackupRecordBase status literals."""
    normalized = (status or "pending").strip().lower()
    if normalized in ("completed", "finished", "skipped_empty"):
        return "completed"
    if normalized in ("running", "in_progress"):
        return "running"
    if normalized in ("failed", "error"):
        return "failed"
    return "pending"


class DorisBackupService(Service[DorisBackupRepository], BackupServiceBase):
    """Global service managing Apache Doris backup repositories, schedules, backups, and restores."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[DorisBackupRepository]:
        """Return the SQLModel class for Doris backup repositories."""
        return DorisBackupRepository

    @classmethod
    def service_path(cls) -> str:
        """Return the API route prefix for Doris backup repositories."""
        return "/backup/doris"

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets for Doris backup repositories."""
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
                "description": "S3 bucket and prefix used to store Doris SQL snapshot backups.",
                "order": 1,
                "fields": ["s3_storage_id", "backup_destination"],
            },
            {
                "id": "policy",
                "label": "Policy",
                "description": "Default snapshot retention settings for this repository.",
                "order": 2,
                "fields": ["default_retention_count"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widget metadata for Doris backup repository fields."""
        base = cls.base_widgets()
        base.update(
            {
                "default_retention_count": {
                    "order": 20,
                    "label": "Default Retention Count",
                    "type": "number",
                    "fieldset": "policy",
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

    async def create(self, data: DorisBackupRepository) -> DorisBackupRepository:
        """Create a new Doris backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().create(data)

    async def update(
        self, model_id: int, data: DorisBackupRepository
    ) -> DorisBackupRepository:
        """Update an existing Doris backup repository after validating S3 storage."""
        await self._validate_s3_storage(data.s3_storage_id)
        return await super().update(model_id, data)

    def _doris_svc(self) -> DorisPlatformService:
        """Instantiate DorisPlatformService sharing the current request and DB session."""
        return DorisPlatformService(self.request, self.session)

    async def _get_project_name(self, project_id: int | None) -> str | None:
        """Resolve a project's display name or slug by ID."""
        if not project_id:
            return None
        proj = await self.session.get(Project, project_id)
        return (proj.title or proj.name) if proj else None

    async def _resolve_repo_s3(
        self, repo: DorisBackupRepository
    ) -> dict[str, Any]:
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

    def _build_env_list(
        self,
        cluster: DorisPlatform,
        namespace: str,
        fe_svc: str,
        repo_name: str,
        s3_info: dict[str, Any],
        secret_name: str,
        retention_count: int,
        db_allowlist: str,
        trigger_type: str,
        backup_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Build the container env var list for Doris backup Jobs and CronJobs."""
        env = [
            {"name": "CLUSTER_NAME", "value": cluster.name},
            {"name": "FE_HOST", "value": f"{fe_svc}.{namespace}.svc.cluster.local"},
            {"name": "FE_PORT", "value": "9030"},
            {"name": "REPO_NAME", "value": repo_name},
            {"name": "S3_BUCKET", "value": s3_info["bucket"]},
            {"name": "S3_PREFIX", "value": s3_info["prefix"]},
            {"name": "S3_ENDPOINT", "value": s3_info["endpoint"]},
            {"name": "S3_REGION", "value": s3_info["region"]},
            {
                "name": "S3_VERIFY_SSL",
                "value": "true" if s3_info["verify_ssl"] else "false",
            },
            {
                "name": "S3_USE_PATH_STYLE",
                "value": "true" if s3_info["use_path_style"] else "false",
            },
            {"name": "RETENTION_COUNT", "value": str(retention_count)},
            {"name": "BACKUP_DATABASES", "value": db_allowlist},
            {"name": "TRIGGER_TYPE", "value": trigger_type},
            {
                "name": "ADMIN_PASSWORD",
                "valueFrom": {
                    "secretKeyRef": {"name": secret_name, "key": "admin_password"}
                },
            },
            {
                "name": "S3_ACCESS_KEY",
                "valueFrom": {
                    "secretKeyRef": {"name": secret_name, "key": "s3_access_key"}
                },
            },
            {
                "name": "S3_SECRET_KEY",
                "valueFrom": {
                    "secretKeyRef": {"name": secret_name, "key": "s3_secret_key"}
                },
            },
        ]
        if backup_id:
            env.append({"name": "BACKUP_ID", "value": backup_id})
        return env

    async def _reconcile_schedule_cronjob(
        self,
        repo: DorisBackupRepository,
        cluster: DorisPlatform,
        sched: DorisBackupSchedule,
    ) -> None:
        """Create or update the Secret, ConfigMap, and CronJob for a Doris backup schedule."""
        doris_svc = self._doris_svc()
        s3_info = await self._resolve_repo_s3(repo)
        kubeconfig = await doris_svc.kubeconfig(cluster)
        namespace = await doris_svc._resolve_namespace(cluster)
        fe_image, fe_image_tag = await doris_svc.resolve_image(
            cluster, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        fe_svc = doris_svc.fe_service_name(cluster)
        repo_name = repository_name_for(cluster.name)
        cronjob_name, secret_name, cm_name = _schedule_resource_names(sched.id)
        admin_pass = _decrypt_or_raw(cluster.admin_password)
        script_py = build_doris_backup_script()
        labels = {
            "manager": "citadel",
            DORIS_BACKUP_CLUSTER_LABEL: cluster.name,
            DORIS_BACKUP_REPO_LABEL: str(repo.id),
            DORIS_BACKUP_SCHED_LABEL: str(sched.id),
        }
        env_list = self._build_env_list(
            cluster,
            namespace,
            fe_svc,
            repo_name,
            s3_info,
            secret_name,
            sched.retention_count,
            sched.databases or "",
            "scheduled",
        )

        def _upsert() -> None:
            k8s_client = doris_svc._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            batch_api = client.BatchV1Api(k8s_client)

            secret_body = client.V1Secret(
                metadata=client.V1ObjectMeta(
                    name=secret_name, namespace=namespace, labels=labels
                ),
                type="Opaque",
                string_data={
                    "admin_password": admin_pass,
                    "s3_access_key": s3_info["access_key"],
                    "s3_secret_key": s3_info["secret_key"],
                },
            )
            try:
                core_v1.read_namespaced_secret(name=secret_name, namespace=namespace)
                core_v1.replace_namespaced_secret(
                    name=secret_name, namespace=namespace, body=secret_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespaced_secret(
                        namespace=namespace, body=secret_body
                    )
                else:
                    raise

            cm_body = client.V1ConfigMap(
                metadata=client.V1ObjectMeta(
                    name=cm_name, namespace=namespace, labels=labels
                ),
                data={"doris_backup.py": script_py},
            )
            try:
                core_v1.read_namespaced_config_map(name=cm_name, namespace=namespace)
                core_v1.replace_namespaced_config_map(
                    name=cm_name, namespace=namespace, body=cm_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespaced_config_map(
                        namespace=namespace, body=cm_body
                    )
                else:
                    raise

            cronjob_body = {
                "apiVersion": "batch/v1",
                "kind": "CronJob",
                "metadata": {
                    "name": cronjob_name,
                    "namespace": namespace,
                    "labels": labels,
                },
                "spec": {
                    "schedule": sched.schedule,
                    "suspend": not sched.enabled,
                    "concurrencyPolicy": "Forbid",
                    "successfulJobsHistoryLimit": 3,
                    "failedJobsHistoryLimit": 3,
                    "jobTemplate": {
                        "metadata": {
                            "labels": {
                                **labels,
                                DORIS_BACKUP_TRIGGER_LABEL: "scheduled",
                            }
                        },
                        "spec": {
                            "backoffLimit": 1,
                            "ttlSecondsAfterFinished": 86400,
                            "template": {
                                "metadata": {
                                    "labels": {
                                        **labels,
                                        DORIS_BACKUP_TRIGGER_LABEL: "scheduled",
                                    }
                                },
                                "spec": {
                                    "restartPolicy": "Never",
                                    "containers": [
                                        {
                                            "name": "doris-backup",
                                            "image": f"{fe_image}:{fe_image_tag}",
                                            "command": [
                                                "python3",
                                                "/scripts/doris_backup.py",
                                            ],
                                            "env": env_list,
                                            "volumeMounts": [
                                                {
                                                    "name": "backup-scripts",
                                                    "mountPath": "/scripts",
                                                    "readOnly": True,
                                                }
                                            ],
                                        }
                                    ],
                                    "volumes": [
                                        {
                                            "name": "backup-scripts",
                                            "configMap": {
                                                "name": cm_name,
                                                "defaultMode": 0o555,
                                            },
                                        }
                                    ],
                                },
                            },
                        },
                    },
                },
            }
            try:
                batch_api.read_namespaced_cron_job(
                    name=cronjob_name, namespace=namespace
                )
                batch_api.replace_namespaced_cron_job(
                    name=cronjob_name, namespace=namespace, body=cronjob_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    batch_api.create_namespaced_cron_job(
                        namespace=namespace, body=cronjob_body
                    )
                else:
                    raise RuntimeError(
                        f"Failed to reconcile CronJob '{cronjob_name}': {exc.reason}"
                    ) from exc

        await asyncio.to_thread(_upsert)

    async def _delete_schedule_resources(
        self, cluster: DorisPlatform, schedule_id: int
    ) -> None:
        """Delete the CronJob, Secret, and ConfigMap associated with a Doris backup schedule."""
        doris_svc = self._doris_svc()
        kubeconfig = await doris_svc.kubeconfig(cluster)
        namespace = await doris_svc._resolve_namespace(cluster)
        cronjob_name, secret_name, cm_name = _schedule_resource_names(schedule_id)

        def _cleanup() -> None:
            k8s_client = doris_svc._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            batch_api = client.BatchV1Api(k8s_client)
            for fn, name in (
                (batch_api.delete_namespaced_cron_job, cronjob_name),
                (core_v1.delete_namespaced_secret, secret_name),
                (core_v1.delete_namespaced_config_map, cm_name),
            ):
                try:
                    fn(name=name, namespace=namespace)
                except client.exceptions.ApiException as exc:
                    if exc.status != 404:
                        raise

        await asyncio.to_thread(_cleanup)

    async def list_schedules(
        self, repo: DorisBackupRepository
    ) -> list[dict[str, Any]]:
        """List all backup schedules defined under this Doris backup repository."""
        stmt = (
            select(DorisBackupSchedule)
            .where(DorisBackupSchedule.repository_id == repo.id)
            .order_by(DorisBackupSchedule.id.desc())
        )
        res = await self.session.exec(stmt)
        schedules = res.all()
        items: list[dict[str, Any]] = []
        for sched in schedules:
            cluster_name = None
            project_name = None
            if sched.platform_id:
                cluster = await self.session.get(DorisPlatform, sched.platform_id)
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
                    "databases": sched.databases,
                    "retention_count": sched.retention_count,
                    "last_run_at": sched.last_run_at.isoformat()
                    if sched.last_run_at
                    else None,
                    "last_status": sched.last_status,
                }
            )
        return items

    async def create_schedule(
        self,
        repo: DorisBackupRepository,
        *,
        name: str,
        platform_id: int,
        schedule: str,
        enabled: bool = True,
        databases: str | None = None,
        retention_count: int | None = None,
    ) -> DorisBackupSchedule:
        """Create a Doris backup schedule and deploy its Kubernetes CronJob."""
        validate_cron_expression(schedule)
        validated_dbs = validate_database_list(databases)
        doris_svc = self._doris_svc()
        cluster = await doris_svc.get(platform_id)

        sched = DorisBackupSchedule(
            repository_id=repo.id,
            platform_id=cluster.id,
            name=name.strip(),
            schedule=schedule.strip(),
            enabled=enabled,
            databases=validated_dbs,
            retention_count=retention_count or repo.default_retention_count,
        )
        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)

        await self._reconcile_schedule_cronjob(repo, cluster, sched)
        return sched

    async def update_schedule(
        self,
        repo: DorisBackupRepository,
        schedule_id: int,
        *,
        name: str | None = None,
        schedule: str | None = None,
        enabled: bool | None = None,
        databases: str | None = None,
        retention_count: int | None = None,
    ) -> DorisBackupSchedule:
        """Update a Doris backup schedule and reconcile its Kubernetes CronJob."""
        sched = await self.session.get(DorisBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")

        if name is not None:
            sched.name = name.strip()
        if schedule is not None:
            sched.schedule = validate_cron_expression(schedule)
        if enabled is not None:
            sched.enabled = enabled
        if databases is not None:
            sched.databases = validate_database_list(databases)
        if retention_count is not None:
            if retention_count < 1 or retention_count > 365:
                raise ValueError("retention_count must be between 1 and 365")
            sched.retention_count = retention_count

        self.session.add(sched)
        await self.session.flush()
        await self.session.refresh(sched)

        if sched.platform_id:
            cluster = await self.session.get(DorisPlatform, sched.platform_id)
            if cluster:
                await self._reconcile_schedule_cronjob(repo, cluster, sched)
        return sched

    async def delete_schedule(
        self, repo: DorisBackupRepository, schedule_id: int
    ) -> dict[str, Any]:
        """Delete a Doris backup schedule and clean up its Kubernetes resources."""
        sched = await self.session.get(DorisBackupSchedule, schedule_id)
        if not sched or sched.repository_id != repo.id:
            raise FileNotFoundError(f"Schedule {schedule_id} not found")

        if sched.platform_id:
            cluster = await self.session.get(DorisPlatform, sched.platform_id)
            if cluster:
                try:
                    await self._delete_schedule_resources(cluster, sched.id)
                except Exception as exc:
                    logger.warning(
                        "Failed to clean up CronJob resources for schedule %s: %s",
                        sched.id,
                        exc,
                    )

        await self.session.delete(sched)
        await self.session.flush()
        return {"status": "deleted", "schedule_id": schedule_id}

    async def list_records(
        self, repo: DorisBackupRepository
    ) -> list[dict[str, Any]]:
        """List all DB-backed Doris backup records for a repository, newest first."""
        stmt = (
            select(DorisBackupRecord)
            .where(DorisBackupRecord.repository_id == repo.id)
            .order_by(DorisBackupRecord.id.desc())
        )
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
                "repo_name": rec.repo_name,
                "job_name": rec.job_name,
                "databases": rec.databases,
                "metadata_json": rec.metadata_json,
            }
            for rec in records
        ]

    async def trigger_backup(
        self,
        repo: DorisBackupRepository,
        *,
        platform_id: int,
        backup_id: str | None = None,
        databases: list[str] | None = None,
    ) -> DorisBackupRecord:
        """Launch a manual Doris backup Job targeting a cluster and record it in the DB."""
        doris_svc = self._doris_svc()
        cluster = await doris_svc.get(platform_id)
        ts_suffix = datetime.now(tz=timezone.utc).strftime("%Y%m%d-%H%M%S")
        resolved_backup_id = validate_backup_id(
            backup_id.strip() if backup_id and backup_id.strip() else f"manual-{ts_suffix}"
        )

        validated_dbs: list[str] = []
        if databases:
            for db in databases:
                safe_db = validate_identifier(db, "database name")
                if safe_db.lower() in SYSTEM_DATABASES:
                    raise ValueError(f"System database '{safe_db}' cannot be backed up")
                if safe_db not in validated_dbs:
                    validated_dbs.append(safe_db)

        s3_info = await self._resolve_repo_s3(repo)
        kubeconfig = await doris_svc.kubeconfig(cluster)
        namespace = await doris_svc._resolve_namespace(cluster)
        fe_image, fe_image_tag = await doris_svc.resolve_image(
            cluster, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        fe_svc = doris_svc.fe_service_name(cluster)
        repo_name = repository_name_for(cluster.name)
        safe_job_suffix = re.sub(
            r"[^a-z0-9-]+", "-", resolved_backup_id.lower()
        ).strip("-")
        job_name = f"{cluster.name}-bkp-{safe_job_suffix}"[:63].rstrip("-")
        secret_name = f"doris-bkp-repo-{repo.id}-secret"
        cm_name = f"doris-bkp-repo-{repo.id}-scripts"
        admin_pass = _decrypt_or_raw(cluster.admin_password)
        script_py = build_doris_backup_script()
        env_list = self._build_env_list(
            cluster,
            namespace,
            fe_svc,
            repo_name,
            s3_info,
            secret_name,
            repo.default_retention_count,
            ",".join(validated_dbs),
            "manual",
            backup_id=resolved_backup_id,
        )

        def _launch() -> None:
            k8s_client = doris_svc._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            batch_api = client.BatchV1Api(k8s_client)

            secret_body = client.V1Secret(
                metadata=client.V1ObjectMeta(
                    name=secret_name,
                    namespace=namespace,
                    labels={
                        "manager": "citadel",
                        DORIS_BACKUP_REPO_LABEL: str(repo.id),
                    },
                ),
                type="Opaque",
                string_data={
                    "admin_password": admin_pass,
                    "s3_access_key": s3_info["access_key"],
                    "s3_secret_key": s3_info["secret_key"],
                },
            )
            try:
                core_v1.read_namespaced_secret(name=secret_name, namespace=namespace)
                core_v1.replace_namespaced_secret(
                    name=secret_name, namespace=namespace, body=secret_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespaced_secret(
                        namespace=namespace, body=secret_body
                    )
                else:
                    raise

            cm_body = client.V1ConfigMap(
                metadata=client.V1ObjectMeta(
                    name=cm_name,
                    namespace=namespace,
                    labels={
                        "manager": "citadel",
                        DORIS_BACKUP_REPO_LABEL: str(repo.id),
                    },
                ),
                data={"doris_backup.py": script_py},
            )
            try:
                core_v1.read_namespaced_config_map(name=cm_name, namespace=namespace)
                core_v1.replace_namespaced_config_map(
                    name=cm_name, namespace=namespace, body=cm_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespaced_config_map(
                        namespace=namespace, body=cm_body
                    )
                else:
                    raise

            job_body = {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "metadata": {
                    "name": job_name,
                    "namespace": namespace,
                    "labels": {
                        "manager": "citadel",
                        DORIS_BACKUP_CLUSTER_LABEL: cluster.name,
                        DORIS_BACKUP_REPO_LABEL: str(repo.id),
                        DORIS_BACKUP_TRIGGER_LABEL: "manual",
                    },
                    "annotations": {
                        DORIS_BACKUP_ID_ANNOTATION: resolved_backup_id,
                    },
                },
                "spec": {
                    "backoffLimit": 1,
                    "ttlSecondsAfterFinished": 86400,
                    "template": {
                        "metadata": {
                            "labels": {
                                "manager": "citadel",
                                DORIS_BACKUP_CLUSTER_LABEL: cluster.name,
                                DORIS_BACKUP_REPO_LABEL: str(repo.id),
                                DORIS_BACKUP_TRIGGER_LABEL: "manual",
                            }
                        },
                        "spec": {
                            "restartPolicy": "Never",
                            "containers": [
                                {
                                    "name": "doris-backup",
                                    "image": f"{fe_image}:{fe_image_tag}",
                                    "command": [
                                        "python3",
                                        "/scripts/doris_backup.py",
                                    ],
                                    "env": env_list,
                                    "volumeMounts": [
                                        {
                                            "name": "backup-scripts",
                                            "mountPath": "/scripts",
                                            "readOnly": True,
                                        }
                                    ],
                                }
                            ],
                            "volumes": [
                                {
                                    "name": "backup-scripts",
                                    "configMap": {
                                        "name": cm_name,
                                        "defaultMode": 0o555,
                                    },
                                }
                            ],
                        },
                    },
                },
            }
            try:
                batch_api.create_namespaced_job(namespace=namespace, body=job_body)
            except client.exceptions.ApiException as exc:
                raise RuntimeError(
                    f"Failed to launch Doris backup Job '{job_name}': {exc.reason}"
                ) from exc

        await asyncio.to_thread(_launch)

        project_name = await self._get_project_name(cluster.project_id)
        record = DorisBackupRecord(
            repository_id=repo.id,
            backup_identifier=resolved_backup_id,
            source_platform_id=cluster.id,
            source_cluster_name=cluster.name,
            source_project_name=project_name,
            trigger_type="manual",
            status="pending",
            started_at=ts_now(),
            repo_name=repo_name,
            job_name=job_name,
            databases=[{"database": d, "status": "pending"} for d in validated_dbs],
        )
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)
        return record

    async def sync_backups(self, repo: DorisBackupRepository) -> dict[str, Any]:
        """Scan S3 manifests across all clusters in this repository and upsert DB records."""
        s3_info = await self._resolve_repo_s3(repo)
        s3_client = build_s3_client(s3_info["storage"])
        manifests = await asyncio.to_thread(
            list_all_repo_s3_manifests,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
        )

        created_count = 0
        updated_count = 0

        for manifest in manifests:
            bkp_id = str(manifest.get("backup_id") or "").strip()
            cluster_name = str(manifest.get("cluster_name") or "").strip()
            if not bkp_id or not cluster_name:
                continue

            rec_stmt = select(DorisBackupRecord).where(
                DorisBackupRecord.repository_id == repo.id,
                DorisBackupRecord.backup_identifier == bkp_id,
                DorisBackupRecord.source_cluster_name == cluster_name,
            )
            rec_res = await self.session.exec(rec_stmt)
            existing = rec_res.first()

            mapped_status = _normalize_manifest_status(manifest.get("status"))
            started_at = _parse_iso_dt(manifest.get("created_at"))
            completed_at = _parse_iso_dt(manifest.get("completed_at"))
            dbs = manifest.get("databases") or []
            repo_name = manifest.get("repo_name") or repository_name_for(cluster_name)
            trigger = str(manifest.get("trigger_type") or "discovered")
            if trigger not in ("manual", "scheduled", "discovered"):
                trigger = "discovered"

            if existing:
                existing.status = mapped_status
                existing.started_at = started_at or existing.started_at
                existing.completed_at = completed_at or existing.completed_at
                existing.repo_name = repo_name or existing.repo_name
                existing.databases = dbs
                existing.error_message = manifest.get("error")
                self.session.add(existing)
                updated_count += 1
            else:
                cluster_stmt = select(DorisPlatform).where(
                    DorisPlatform.name == cluster_name
                )
                c_res = await self.session.exec(cluster_stmt)
                cluster = c_res.first()
                project_name = (
                    await self._get_project_name(cluster.project_id)
                    if cluster
                    else None
                )
                new_rec = DorisBackupRecord(
                    repository_id=repo.id,
                    backup_identifier=bkp_id,
                    source_platform_id=cluster.id if cluster else None,
                    source_cluster_name=cluster_name,
                    source_project_name=project_name,
                    trigger_type=trigger,
                    status=mapped_status,
                    started_at=started_at,
                    completed_at=completed_at,
                    error_message=manifest.get("error"),
                    repo_name=repo_name,
                    databases=dbs,
                )
                self.session.add(new_rec)
                created_count += 1

        await self.session.flush()
        return {
            "status": "synced",
            "created": created_count,
            "updated": updated_count,
            "errors": [],
        }

    async def get_backup_job_logs(
        self,
        repo: DorisBackupRepository,
        record_id: int,
        *,
        tail_lines: int = 2000,
    ) -> dict[str, Any]:
        """Fetch sanitized logs for a Doris backup record's Kubernetes Job or S3 fallback."""
        rec = await self.session.get(DorisBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")

        s3_info = await self._resolve_repo_s3(repo)
        secrets_to_redact = [s3_info["access_key"], s3_info["secret_key"]]
        logs_parts: list[str] = []

        if rec.job_name and rec.source_platform_id:
            safe_job = validate_job_name(rec.job_name)
            cluster = await self.session.get(DorisPlatform, rec.source_platform_id)
            if cluster:
                secrets_to_redact.append(_decrypt_or_raw(cluster.admin_password))
                doris_svc = self._doris_svc()
                kubeconfig = await doris_svc.kubeconfig(cluster)
                namespace = await doris_svc._resolve_namespace(cluster)

                def _read_pod_logs() -> list[str]:
                    k8s_client = doris_svc._build_k8s_client(kubeconfig)
                    core_v1 = client.CoreV1Api(k8s_client)
                    pods = core_v1.list_namespaced_pod(
                        namespace=namespace, label_selector=f"job-name={safe_job}"
                    )
                    collected: list[str] = []
                    for pod in pods.items:
                        if not pod.metadata or not pod.metadata.name:
                            continue
                        try:
                            text = core_v1.read_namespaced_pod_log(
                                name=pod.metadata.name,
                                namespace=namespace,
                                tail_lines=tail_lines,
                            )
                            if text:
                                collected.append(text)
                        except client.exceptions.ApiException:
                            continue
                    return collected

                try:
                    logs_parts = await asyncio.to_thread(_read_pod_logs)
                except Exception as exc:
                    logger.warning("Failed to fetch pod logs for %s: %s", safe_job, exc)

        combined = "\n".join(logs_parts).strip()
        if not combined:
            s3_client = build_s3_client(s3_info["storage"])
            manifest = await asyncio.to_thread(
                get_s3_manifest,
                s3_client,
                s3_info["bucket"],
                s3_info["prefix"],
                rec.source_cluster_name,
                rec.backup_identifier,
            )
            if manifest and manifest.get("logs"):
                combined = str(manifest["logs"])

        return {
            "record_id": rec.id,
            "job_name": rec.job_name,
            "logs": sanitize_log_text(combined, secrets_to_redact),
        }

    async def delete_backup(
        self, repo: DorisBackupRepository, record_id: int
    ) -> dict[str, Any]:
        """Delete a Doris backup snapshot and manifest from S3 and remove its DB record."""
        rec = await self.session.get(DorisBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")

        s3_info = await self._resolve_repo_s3(repo)
        s3_client = build_s3_client(s3_info["storage"])
        manifest = await asyncio.to_thread(
            get_s3_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            rec.source_cluster_name,
            rec.backup_identifier,
        )
        deleted_objects = 0
        if manifest:
            deleted_objects = await asyncio.to_thread(
                delete_s3_backup_and_manifest,
                s3_client,
                s3_info["bucket"],
                s3_info["prefix"],
                rec.source_cluster_name,
                manifest,
            )

        await self.session.delete(rec)
        await self.session.flush()
        return {
            "status": "deleted",
            "record_id": record_id,
            "deleted_objects": deleted_objects,
        }

    async def start_restore(
        self,
        repo: DorisBackupRepository,
        *,
        record_id: int,
        target_doris_id: int,
        databases: list[str] | None = None,
        replication_num: int | None = None,
    ) -> dict[str, Any]:
        """Enqueue a crash-resilient Doris native SQL restore workflow onto a target cluster."""
        rec = await self.session.get(DorisBackupRecord, record_id)
        if not rec or rec.repository_id != repo.id:
            raise FileNotFoundError(f"Backup record {record_id} not found")

        s3_info = await self._resolve_repo_s3(repo)
        s3_client = build_s3_client(s3_info["storage"])
        manifest = await asyncio.to_thread(
            get_s3_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            rec.source_cluster_name,
            rec.backup_identifier,
        )
        if not manifest:
            raise FileNotFoundError(
                f"Backup manifest '{rec.backup_identifier}' not found in S3"
            )

        finished_entries = [
            entry
            for entry in (manifest.get("databases") or [])
            if isinstance(entry, dict)
            and entry.get("status") == "finished"
            and entry.get("snapshot_name")
            and entry.get("backup_timestamp")
        ]
        if databases:
            allow = {validate_identifier(d, "database name") for d in databases}
            selected_entries = [
                e for e in finished_entries if e.get("database") in allow
            ]
        else:
            selected_entries = finished_entries

        if not selected_entries:
            raise ValueError(
                f"No restorable completed databases found in backup '{rec.backup_identifier}'."
            )

        doris_svc = self._doris_svc()
        target_model = await doris_svc.get(target_doris_id)
        target_state = await doris_svc.platform_state(target_model)
        if not target_state or not target_state.active or target_state.status != "online":
            raise ValueError(
                f"Target Doris cluster '{target_model.name}' must be active and online."
            )
        existing_rs = (target_state.extra_data or {}).get("restore_state")
        if isinstance(existing_rs, dict) and existing_rs.get("status") == "in_progress":
            raise ValueError(
                f"A restore workflow is already in progress on '{target_model.name}'."
            )

        same_cluster = (
            rec.source_platform_id is not None
            and rec.source_platform_id == target_model.id
        )
        target_mode = "same_cluster" if same_cluster else "existing_cluster"
        repo_name = str(
            manifest.get("repo_name")
            or rec.repo_name
            or repository_name_for(rec.source_cluster_name)
        )
        effective_rep = replication_num or min(3, target_model.be_replicas)
        if effective_rep < 1 or effective_rep > target_model.be_replicas:
            raise ValueError(
                f"replication_num must be between 1 and target BE replicas ({target_model.be_replicas})"
            )

        user = (
            await get_current_user(self.request, self.session)
            if settings.enable_auth
            else None
        )
        triggered_by = getattr(user, "email", None) or getattr(user, "username", None)

        restore_state = build_doris_restore_state(
            source_id=rec.source_platform_id or target_model.id,
            source_name=rec.source_cluster_name,
            target_id=target_model.id,
            target_name=target_model.name,
            target_mode=target_mode,
            backup_id=rec.backup_identifier,
            repo_name=repo_name,
            backup_destination=s3_info["location"],
            s3_storage_id=repo.s3_storage_id,
            databases=selected_entries,
            replication_num=effective_rep,
            cleanup_repo=not same_cluster,
        )
        run = await create_task_run(
            self.session,
            task_type="doris_restore",
            resource_type="doris",
            resource_id=target_model.id,
            related_resource_type="doris_backup_repo",
            related_resource_id=repo.id,
            resource_name=target_model.name,
            operation=f"restore:{target_mode}",
            steps=restore_state["steps"],
            context=restore_state["context"],
            triggered_by=triggered_by,
        )
        restore_state["run_id"] = run.id
        extra = dict(target_state.extra_data or {})
        extra["restore_state"] = restore_state
        target_state.extra_data = extra
        flag_modified(target_state, "extra_data")
        self.session.add(target_state)
        await self.session.flush()

        celery_app.send_task(
            "citadel.tasks.doris_backup_tasks.execute_doris_restore_task",
            args=[target_model.id],
        )
        return {
            "target": await doris_svc.post_process_model(target_model),
            "restore_state": restore_state,
        }
