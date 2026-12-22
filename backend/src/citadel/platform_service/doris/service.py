# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import os
import re
import secrets
from typing import Any, Optional

from kubernetes import client
from sqlalchemy.orm.attributes import flag_modified

from citadel.celery_app import app as celery_app
from citadel.config import settings
from citadel.crypto import decrypt_password
from citadel.fw.auth.service import get_current_user
from citadel.fw.model import ts_now
from citadel.fw.permission import has_permission
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.service.project.model import Project
from citadel.service.s3_storage import S3StorageService
from citadel.tasks.tracker import create_task_run, sync_task_run
from .backup_helpers import (
    SYSTEM_DATABASES,
    build_create_repository_sql,
    build_doris_backup_script,
    build_s3_client,
    delete_s3_backup_and_manifest,
    exec_doris_sql_in_fe_pod,
    get_s3_manifest,
    list_s3_manifests,
    parse_s3_uri,
    parse_tsv_rows,
    repository_name_for,
    sanitize_log_text,
    should_use_path_style,
    validate_backup_id,
    validate_identifier,
    validate_job_name,
)
from .model import DorisPlatform, DorisPlatformState

logger = logging.getLogger(__name__)

DORIS_BACKUP_CLUSTER_LABEL = "citadel.dataxera.com/doris-backup-cluster"
DORIS_BACKUP_TRIGGER_LABEL = "citadel.dataxera.com/doris-backup-trigger"
DORIS_BACKUP_ID_ANNOTATION = "citadel.dataxera.com/doris-backup-id"


def build_doris_restore_state(
    *,
    source_id: int,
    source_name: str,
    target_id: int,
    target_name: str,
    target_mode: str,
    backup_id: str,
    repo_name: str,
    backup_destination: str,
    s3_storage_id: int,
    databases: list[dict[str, Any]],
    replication_num: int,
    cleanup_repo: bool,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Build initial restore_state payload for a crash-resilient Doris SQL restore workflow."""
    now = ts_now().isoformat()
    steps: list[dict[str, Any]] = []
    if target_mode == "new_cluster":
        steps.append(
            {
                "key": "deploy_and_wait_target",
                "label": "Deploy target Doris cluster & wait for FE/BE readiness",
                "status": "pending",
                "message": "Queued for execution",
                "updated_at": now,
                "attempts": 0,
            }
        )
    steps.extend(
        [
            {
                "key": "configure_repository",
                "label": "Configure S3 backup repository in Doris",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "restore_databases",
                "label": "Restore database snapshots from S3",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "verify_and_cleanup",
                "label": "Verify restored tables & clean up temporary repository",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
        ]
    )
    return {
        "run_id": run_id,
        "operation": "restore",
        "target_mode": target_mode,
        "status": "in_progress",
        "started_at": now,
        "updated_at": now,
        "completed_at": None,
        "error": None,
        "context": {
            "source_id": source_id,
            "source_name": source_name,
            "target_id": target_id,
            "target_name": target_name,
            "target_mode": target_mode,
            "backup_id": backup_id,
            "repo_name": repo_name,
            "backup_destination": backup_destination,
            "s3_storage_id": s3_storage_id,
            "databases": databases,
            "replication_num": replication_num,
            "cleanup_repo": cleanup_repo,
            "completed_databases": [],
            "verified_databases": {},
        },
        "steps": steps,
    }


def _decrypt_or_raw(value: str | None) -> str:
    """Decrypt a Fernet-encrypted value, returning the raw string on legacy plaintext."""
    if not value:
        return ""
    try:
        return decrypt_password(value)
    except Exception:
        return value


def _serialize_job(job: Any) -> dict[str, Any]:
    """Convert a Kubernetes batch/v1 Job object into a UI-friendly dictionary."""
    meta = job.metadata
    status = job.status
    annotations = (meta.annotations or {}) if meta else {}
    labels = (meta.labels or {}) if meta else {}
    succeeded = int((status.succeeded if status else 0) or 0)
    failed = int((status.failed if status else 0) or 0)
    active = int((status.active if status else 0) or 0)
    if succeeded > 0:
        phase = "completed"
    elif failed > 0 and active == 0:
        phase = "failed"
    elif active > 0:
        phase = "running"
    else:
        phase = "pending"
    return {
        "name": meta.name if meta else "",
        "backup_id": annotations.get(DORIS_BACKUP_ID_ANNOTATION) or (meta.name if meta else ""),
        "trigger_type": labels.get(DORIS_BACKUP_TRIGGER_LABEL, "manual"),
        "phase": phase,
        "active": active,
        "succeeded": succeeded,
        "failed": failed,
        "started_at": status.start_time.isoformat() if (status and status.start_time) else None,
        "completed_at": status.completion_time.isoformat() if (status and status.completion_time) else None,
    }


class DorisPlatformService(PlatformService[DorisPlatform]):
    """Platform service for provisioning and managing coupled Apache Doris (FE + BE) clusters."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[DorisPlatformState] = DorisPlatformState

    @classmethod
    def model_class(cls) -> type[DorisPlatform]:
        """Return the DorisPlatform model class."""
        return DorisPlatform

    @classmethod
    def service_path(cls) -> str:
        """Return the base API path for this service."""
        return "/platform/doris"

    @classmethod
    def fe_service_name(cls, model: DorisPlatform) -> str:
        """Return the Kubernetes Service name for coupled Doris FE."""
        return f"{model.name}-fe-service"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Return fields not exposed in standard create/edit form schemas."""
        return super().internal_fields() + [
            "admin_password",
            "operator_password",
            "restored_from_id",
        ]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Return fields redacted in API responses."""
        return ["admin_password", "operator_password"]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["fe_storage_size", "be_storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Apache Doris configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title"],
            },
            {
                "id": "fe_resources",
                "label": "FE Resources & Scaling",
                "description": "Frontend (FE) replicas, CPU/memory, JVM heap, metadata storage, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "fe_cluster_role",
                    "fe_deployment_method",
                    "fe_replicas",
                    "fe_cpu_request",
                    "fe_cpu_limit",
                    "fe_mem_request",
                    "fe_mem_limit",
                    "fe_jvm_xms_gb",
                    "fe_jvm_xmx_gb",
                    "fe_jvm_extra_opts",
                    "fe_storage_size",
                ],
            },
            {
                "id": "be_resources",
                "label": "BE Resources & Scaling",
                "description": "Backend (BE) replicas, CPU/memory, engine tunables, storage, and Kubernetes placement.",
                "order": 2,
                "fields": [
                    "be_cluster_role",
                    "be_deployment_method",
                    "be_replicas",
                    "be_cpu_request",
                    "be_cpu_limit",
                    "be_mem_request",
                    "be_mem_limit",
                    "be_mem_limit_pct",
                    "be_max_compaction_threads",
                    "be_storage_size",
                ],
            },
            {
                "id": "backup",
                "label": "Backups",
                "description": "Scheduled native SQL BACKUP SNAPSHOT to S3 with retention and optional database allowlist.",
                "order": 3,
                "fields": [
                    "enable_backup",
                    "backup_destination",
                    "s3_storage_id",
                    "backup_schedule",
                    "backup_retention_count",
                    "backup_databases",
                ],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return the DynamicForm widgets configuration for UI fields."""
        return {
            **super().widgets(),
            **cls.placement_widgets("fe", "FE", 7.8),
            **cls.placement_widgets("be", "BE", 8.8),
            "fe_replicas": {
                "order": 8,
                "type": "range",
                "min": 1,
                "max": 9,
                "step": 2,
                "label": "FE Replicas",
            },
            "be_replicas": {
                "order": 9,
                "type": "range",
                "min": 1,
                "max": 16,
                "step": 1,
                "label": "BE Replicas",
            },
            "fe_storage_size": {
                "order": 20,
                "label": "FE Storage Size (Meta)",
            },
            "be_storage_size": {
                "order": 21,
                "label": "BE Storage Size (Data)",
            },
            "fe_cpu_request": {
                "order": 10,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "FE CPU Request",
            },
            "fe_cpu_limit": {
                "order": 11,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "FE CPU Limit",
            },
            "fe_mem_request": {
                "order": 12,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "FE Memory Request (Gi)",
            },
            "fe_mem_limit": {
                "order": 13,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "FE Memory Limit (Gi)",
            },
            "fe_jvm_xms_gb": {
                "order": 13.1,
                "type": "range",
                "min": 0.5,
                "max": 48,
                "step": 0.5,
                "label": "FE JVM Initial Heap -Xms (Gi)",
            },
            "fe_jvm_xmx_gb": {
                "order": 13.2,
                "type": "range",
                "min": 0.5,
                "max": 48,
                "step": 0.5,
                "label": "FE JVM Max Heap -Xmx (Gi)",
            },
            "fe_jvm_extra_opts": {
                "order": 13.3,
                "label": "FE JVM Extra Options",
                "column_span": 2,
            },
            "be_cpu_request": {
                "order": 14,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "BE CPU Request",
            },
            "be_cpu_limit": {
                "order": 15,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "BE CPU Limit",
            },
            "be_mem_request": {
                "order": 16,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "BE Memory Request (Gi)",
            },
            "be_mem_limit": {
                "order": 17,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "BE Memory Limit (Gi)",
            },
            "be_mem_limit_pct": {
                "order": 17.1,
                "type": "range",
                "min": 50,
                "max": 90,
                "step": 5,
                "label": "BE Engine Memory Limit (%)",
            },
            "be_max_compaction_threads": {
                "order": 17.2,
                "type": "range",
                "min": 1,
                "max": 16,
                "step": 1,
                "label": "BE Max Compaction Threads",
            },
            "enable_backup": {
                "order": 30,
                "type": "boolean",
                "label": "Enable Scheduled Backups",
                "fieldset": "backup",
            },
            "backup_destination": {
                "order": 31,
                "label": "Backup S3 Location",
                "type": "s3-location",
                "scheme": "s3",
                "path_label": "Backup Path",
                "path_placeholder": "e.g. doris/backups",
                "fieldset": "backup",
                "column_span": 2,
                "storage_field": "s3_storage_id",
                "merged_fields": ["s3_storage_id"],
            },
            "s3_storage_id": {
                "order": 32,
                "label": "S3 Storage",
                "fieldset": "backup",
            },
            "backup_schedule": {
                "order": 33,
                "label": "Backup Schedule (Cron)",
                "placeholder": "0 2 * * *",
                "fieldset": "backup",
            },
            "backup_retention_count": {
                "order": 34,
                "type": "range",
                "min": 1,
                "max": 365,
                "step": 1,
                "label": "Retention (Snapshots)",
                "fieldset": "backup",
            },
            "backup_databases": {
                "order": 35,
                "label": "Database Allowlist (Optional)",
                "placeholder": "Leave empty for all user databases (comma-separated)",
                "column_span": 2,
                "fieldset": "backup",
            },
        }

    async def _resolve_s3_details(
        self, s3_storage_id: int, destination: str
    ) -> dict[str, Any]:
        """Load S3Storage and parse URI into normalized endpoint, credentials, bucket, and prefix."""
        s3_svc = await S3StorageService.get_service(self.request, self.session)
        s3_storage = await s3_svc.get(s3_storage_id)
        if not s3_storage:
            raise ValueError(f"S3 storage {s3_storage_id} not found")
        bucket, prefix = parse_s3_uri(destination)
        region = (s3_storage.region or "us-east-1").strip()
        endpoint = (
            (s3_storage.endpoint_url or "").strip()
            or f"https://s3.{region}.amazonaws.com"
        )
        return {
            "storage": s3_storage,
            "bucket": bucket,
            "prefix": prefix,
            "location": destination.strip().rstrip("/"),
            "endpoint": endpoint,
            "region": region,
            "access_key": s3_storage.access_key,
            "secret_key": _decrypt_or_raw(s3_storage.secret_key),
            "verify_ssl": bool(s3_storage.verify_ssl),
            "use_path_style": should_use_path_style(s3_storage.endpoint_url),
        }

    async def template_vars(self, model: DorisPlatform) -> dict:
        """Resolve template variables required to render coupled Doris manifests."""
        vars = model.model_dump()

        # Backfill nullable ORM fields for legacy DB rows
        vars.update(DorisPlatform._compute_memory_defaults(vars))
        if vars.get("fe_jvm_extra_opts") is None:
            vars["fe_jvm_extra_opts"] = "-XX:+UseG1GC"
        if vars.get("be_mem_limit_pct") is None:
            vars["be_mem_limit_pct"] = 80
        if vars.get("be_max_compaction_threads") is None:
            vars["be_max_compaction_threads"] = 4
        if vars.get("enable_backup") is None:
            vars["enable_backup"] = False
        if vars.get("backup_schedule") is None:
            vars["backup_schedule"] = "0 2 * * *"
        if vars.get("backup_retention_count") is None:
            vars["backup_retention_count"] = 7
        if vars.get("backup_databases") is None:
            vars["backup_databases"] = ""

        vars["fe_jvm_xms_mb"] = int(round((vars.get("fe_jvm_xms_gb") or 3.0) * 1024))
        vars["fe_jvm_xmx_mb"] = int(round((vars.get("fe_jvm_xmx_gb") or 3.0) * 1024))
        vars["fe_service_name"] = self.fe_service_name(model)
        vars["admin_password"] = _decrypt_or_raw(model.admin_password)

        vars["operator_username"] = "doris_operator"
        operator_pass = _decrypt_or_raw(model.operator_password)
        vars["operator_password"] = operator_pass or secrets.token_urlsafe(16)

        vars["fe_image"], vars["fe_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        vars["be_image"], vars["be_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "be-4.1.5", image_key="be"
        )

        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "doris", "main", "ghcr.io/dataxera/citadel/charts", "doris", "0.1.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version

        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain

        vars["backup_repo_name"] = repository_name_for(model.name)
        backup_s3_configured = bool(model.s3_storage_id and model.backup_destination)
        vars["backup_s3_configured"] = backup_s3_configured
        if backup_s3_configured:
            s3_info = await self._resolve_s3_details(
                model.s3_storage_id, model.backup_destination
            )
            vars["backup_s3_bucket"] = s3_info["bucket"]
            vars["backup_s3_prefix"] = s3_info["prefix"]
            vars["backup_s3_endpoint"] = s3_info["endpoint"]
            vars["backup_s3_region"] = s3_info["region"]
            vars["backup_s3_access_key"] = s3_info["access_key"]
            vars["backup_s3_secret_key"] = s3_info["secret_key"]
            vars["backup_s3_verify_ssl"] = s3_info["verify_ssl"]
            vars["backup_s3_use_path_style"] = s3_info["use_path_style"]
            vars["backup_script_py"] = build_doris_backup_script()

        component_labels = [
            ("fe", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "fe"}),
            ("be", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "be"}),
        ]
        self.populate_component_scheduling_vars(model, vars, component_labels)

        return vars

    async def list_backups(self, model: DorisPlatform) -> dict[str, Any]:
        """List S3 backup manifests, CronJob schedule info, recent Jobs, and active restore state."""
        state = await self.platform_state(model)
        restore_state = (
            (state.extra_data or {}).get("restore_state")
            if state and isinstance(state.extra_data, dict)
            else None
        )
        configured = bool(model.s3_storage_id and model.backup_destination)
        repo_name = repository_name_for(model.name)
        if not configured:
            return {
                "enabled": bool(model.enable_backup),
                "configured": False,
                "repo_name": repo_name,
                "backup_destination": model.backup_destination,
                "backup_schedule": model.backup_schedule or "0 2 * * *",
                "backup_retention_count": model.backup_retention_count or 7,
                "backup_databases": model.backup_databases,
                "snapshots": [],
                "jobs": [],
                "cronjob": None,
                "restore_state": restore_state,
            }

        s3_info = await self._resolve_s3_details(
            model.s3_storage_id, model.backup_destination
        )
        s3_client = build_s3_client(s3_info["storage"])
        snapshots = await asyncio.to_thread(
            list_s3_manifests,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            model.name,
        )

        cronjob_info: dict[str, Any] | None = None
        jobs: list[dict[str, Any]] = []
        try:
            kubeconfig = await self.kubeconfig(model)
            namespace = await self._resolve_namespace(model)

            def _read_k8s() -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
                k8s_client = self._build_k8s_client(kubeconfig)
                batch_api = client.BatchV1Api(k8s_client)
                cj_data: dict[str, Any] | None = None
                try:
                    cj = batch_api.read_namespaced_cron_job(
                        name=f"{model.name}-backup", namespace=namespace
                    )
                    cj_data = {
                        "name": cj.metadata.name if cj.metadata else f"{model.name}-backup",
                        "schedule": cj.spec.schedule if cj.spec else model.backup_schedule,
                        "suspend": bool(cj.spec.suspend) if cj.spec else False,
                        "last_schedule_time": (
                            cj.status.last_schedule_time.isoformat()
                            if (cj.status and cj.status.last_schedule_time)
                            else None
                        ),
                        "last_successful_time": (
                            cj.status.last_successful_time.isoformat()
                            if (cj.status and cj.status.last_successful_time)
                            else None
                        ),
                    }
                except client.exceptions.ApiException as exc:
                    if exc.status != 404:
                        logger.warning(
                            "Failed to inspect Doris backup CronJob for '%s': %s",
                            model.name,
                            exc.reason,
                        )
                job_list = batch_api.list_namespaced_job(
                    namespace=namespace,
                    label_selector=f"{DORIS_BACKUP_CLUSTER_LABEL}={model.name}",
                )
                serialized = [_serialize_job(j) for j in (job_list.items or [])]
                serialized.sort(
                    key=lambda item: str(item.get("started_at") or ""), reverse=True
                )
                return cj_data, serialized[:20]

            cronjob_info, jobs = await asyncio.to_thread(_read_k8s)
        except Exception as exc:
            logger.warning(
                "Could not query Kubernetes backup jobs for Doris '%s' (returning S3 manifests): %s",
                model.name,
                exc,
            )

        return {
            "enabled": bool(model.enable_backup),
            "configured": True,
            "repo_name": repo_name,
            "backup_destination": model.backup_destination,
            "backup_schedule": model.backup_schedule or "0 2 * * *",
            "backup_retention_count": model.backup_retention_count or 7,
            "backup_databases": model.backup_databases,
            "snapshots": snapshots,
            "jobs": jobs,
            "cronjob": cronjob_info,
            "restore_state": restore_state,
        }

    async def get_backup(self, model: DorisPlatform, backup_id: str) -> dict[str, Any]:
        """Fetch detailed manifest metadata for a single Doris backup snapshot."""
        safe_id = validate_backup_id(backup_id)
        if not model.s3_storage_id or not model.backup_destination:
            raise ValueError("S3 backup storage is not configured for this Doris cluster.")
        s3_info = await self._resolve_s3_details(
            model.s3_storage_id, model.backup_destination
        )
        s3_client = build_s3_client(s3_info["storage"])
        manifest = await asyncio.to_thread(
            get_s3_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            model.name,
            safe_id,
        )
        if not manifest:
            raise FileNotFoundError(f"Backup snapshot '{safe_id}' not found")
        return manifest

    async def trigger_backup(
        self,
        model: DorisPlatform,
        *,
        backup_id: str | None = None,
        databases: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a one-shot Kubernetes Job executing native Doris SQL BACKUP SNAPSHOT."""
        if not model.s3_storage_id or not model.backup_destination:
            raise ValueError(
                "Configure an S3 storage and backup destination before triggering a backup."
            )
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
        elif model.backup_databases:
            validated_dbs = [
                validate_identifier(d, "database name")
                for d in model.backup_databases.split(",")
                if d.strip()
            ]

        s3_info = await self._resolve_s3_details(
            model.s3_storage_id, model.backup_destination
        )
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        fe_image, fe_image_tag = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        fe_svc = self.fe_service_name(model)
        repo_name = repository_name_for(model.name)
        safe_job_suffix = re.sub(r"[^a-z0-9-]+", "-", resolved_backup_id.lower()).strip("-")
        job_name = f"{model.name}-bkp-{safe_job_suffix}"[:63].rstrip("-")
        db_allowlist = ",".join(validated_dbs)
        retention_count = str(model.backup_retention_count or 7)
        secret_name = f"{model.name}-backup-secret"
        cm_name = f"{model.name}-backup-scripts"
        admin_pass = _decrypt_or_raw(model.admin_password)
        script_py = build_doris_backup_script()

        def _create_job() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            batch_api = client.BatchV1Api(k8s_client)

            # Ensure secret and script ConfigMap exist even when enable_backup is False.
            secret_body = client.V1Secret(
                metadata=client.V1ObjectMeta(
                    name=secret_name,
                    namespace=namespace,
                    labels={"manager": "citadel", DORIS_BACKUP_CLUSTER_LABEL: model.name},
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
                    core_v1.create_namespaced_secret(namespace=namespace, body=secret_body)
                else:
                    raise

            cm_body = client.V1ConfigMap(
                metadata=client.V1ObjectMeta(
                    name=cm_name,
                    namespace=namespace,
                    labels={"manager": "citadel", DORIS_BACKUP_CLUSTER_LABEL: model.name},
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
                    core_v1.create_namespaced_config_map(namespace=namespace, body=cm_body)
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
                        DORIS_BACKUP_CLUSTER_LABEL: model.name,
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
                                DORIS_BACKUP_CLUSTER_LABEL: model.name,
                                DORIS_BACKUP_TRIGGER_LABEL: "manual",
                            }
                        },
                        "spec": {
                            "restartPolicy": "Never",
                            "containers": [
                                {
                                    "name": "doris-backup",
                                    "image": f"{fe_image}:{fe_image_tag}",
                                    "command": ["python3", "/scripts/doris_backup.py"],
                                    "env": [
                                        {"name": "CLUSTER_NAME", "value": model.name},
                                        {
                                            "name": "FE_HOST",
                                            "value": f"{fe_svc}.{namespace}.svc.cluster.local",
                                        },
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
                                        {"name": "RETENTION_COUNT", "value": retention_count},
                                        {"name": "BACKUP_DATABASES", "value": db_allowlist},
                                        {"name": "BACKUP_ID", "value": resolved_backup_id},
                                        {"name": "TRIGGER_TYPE", "value": "manual"},
                                        {
                                            "name": "ADMIN_PASSWORD",
                                            "valueFrom": {
                                                "secretKeyRef": {
                                                    "name": secret_name,
                                                    "key": "admin_password",
                                                }
                                            },
                                        },
                                        {
                                            "name": "S3_ACCESS_KEY",
                                            "valueFrom": {
                                                "secretKeyRef": {
                                                    "name": secret_name,
                                                    "key": "s3_access_key",
                                                }
                                            },
                                        },
                                        {
                                            "name": "S3_SECRET_KEY",
                                            "valueFrom": {
                                                "secretKeyRef": {
                                                    "name": secret_name,
                                                    "key": "s3_secret_key",
                                                }
                                            },
                                        },
                                    ],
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
                                    "configMap": {"name": cm_name, "defaultMode": 0o555},
                                }
                            ],
                        },
                    },
                },
            }
            created = batch_api.create_namespaced_job(namespace=namespace, body=job_body)
            return _serialize_job(created)

        return await asyncio.to_thread(_create_job)

    async def delete_backup(self, model: DorisPlatform, backup_id: str) -> dict[str, Any]:
        """Delete a Doris backup snapshot's S3 objects, manifest, and matching manual Job."""
        safe_id = validate_backup_id(backup_id)
        if not model.s3_storage_id or not model.backup_destination:
            raise ValueError("S3 backup storage is not configured for this Doris cluster.")
        s3_info = await self._resolve_s3_details(
            model.s3_storage_id, model.backup_destination
        )
        s3_client = build_s3_client(s3_info["storage"])
        manifest = await asyncio.to_thread(
            get_s3_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            model.name,
            safe_id,
        )
        if not manifest:
            raise FileNotFoundError(f"Backup snapshot '{safe_id}' not found")

        deleted_objects = await asyncio.to_thread(
            delete_s3_backup_and_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            model.name,
            manifest,
        )

        try:
            kubeconfig = await self.kubeconfig(model)
            namespace = await self._resolve_namespace(model)
            safe_job_suffix = re.sub(r"[^a-z0-9-]+", "-", safe_id.lower()).strip("-")
            job_name = f"{model.name}-bkp-{safe_job_suffix}"[:63].rstrip("-")

            def _delete_job() -> None:
                k8s_client = self._build_k8s_client(kubeconfig)
                batch_api = client.BatchV1Api(k8s_client)
                try:
                    batch_api.delete_namespaced_job(
                        name=job_name,
                        namespace=namespace,
                        propagation_policy="Background",
                    )
                except client.exceptions.ApiException as exc:
                    if exc.status != 404:
                        logger.warning(
                            "Failed to delete manual Doris backup Job '%s': %s",
                            job_name,
                            exc.reason,
                        )

            await asyncio.to_thread(_delete_job)
        except Exception as exc:
            logger.debug("Skipping K8s backup Job cleanup for '%s': %s", safe_id, exc)

        return {"backup_id": safe_id, "deleted_objects": deleted_objects}

    async def get_backup_job_logs(
        self,
        model: DorisPlatform,
        job_name: str,
        *,
        tail_lines: int = 2000,
    ) -> dict[str, Any]:
        """Fetch sanitized logs for a Doris backup Job from K8s pods with S3 manifest fallback."""
        safe_job = validate_job_name(job_name)
        safe_tail = max(1, min(int(tail_lines or 2000), 10000))
        max_chars = 250_000
        admin_pass = _decrypt_or_raw(model.admin_password)
        secrets_to_redact: list[str] = [admin_pass] if admin_pass else []
        backup_id: str | None = None
        pod_names: list[str] = []
        primary_pod: str | None = None
        log_sections: list[str] = []
        source = "unavailable"
        truncated = False

        try:
            kubeconfig = await self.kubeconfig(model)
            namespace = await self._resolve_namespace(model)

            def _read_job_logs() -> tuple[str | None, list[str], str | None, list[str]]:
                k8s_client = self._build_k8s_client(kubeconfig)
                batch_api = client.BatchV1Api(k8s_client)
                core_v1 = client.CoreV1Api(k8s_client)

                job = batch_api.read_namespaced_job(name=safe_job, namespace=namespace)
                meta = job.metadata
                labels = (meta.labels or {}) if meta else {}
                annotations = (meta.annotations or {}) if meta else {}
                if labels.get(DORIS_BACKUP_CLUSTER_LABEL) != model.name:
                    raise FileNotFoundError(
                        f"Backup job '{safe_job}' does not belong to Doris cluster '{model.name}'"
                    )
                resolved_bkp_id = annotations.get(DORIS_BACKUP_ID_ANNOTATION) or None

                pods = core_v1.list_namespaced_pod(
                    namespace=namespace,
                    label_selector=f"job-name={safe_job}",
                )
                pod_items = sorted(
                    list(pods.items or []),
                    key=lambda p: (
                        p.metadata.creation_timestamp.isoformat()
                        if (p.metadata and p.metadata.creation_timestamp)
                        else ""
                    ),
                    reverse=True,
                )[:5]
                names = [p.metadata.name for p in pod_items if p.metadata and p.metadata.name]
                sections: list[str] = []
                for pod in pod_items:
                    p_name = pod.metadata.name if pod.metadata else ""
                    if not p_name:
                        continue
                    statuses = (pod.status.container_statuses or []) if pod.status else []
                    restarted = any(
                        (cs.name == "doris-backup" and int(cs.restart_count or 0) > 0)
                        for cs in statuses
                    )
                    phase = (pod.status.phase if pod.status else "") or "Unknown"
                    if restarted:
                        try:
                            prev_log = core_v1.read_namespaced_pod_log(
                                name=p_name,
                                namespace=namespace,
                                container="doris-backup",
                                previous=True,
                                tail_lines=safe_tail,
                            )
                            if prev_log:
                                sections.append(
                                    f"=== Pod {p_name} (previous attempt, phase={phase}) ===\n{prev_log.rstrip()}"
                                )
                        except Exception as exc:
                            logger.debug(
                                "Could not read previous container log for pod '%s': %s",
                                p_name,
                                exc,
                            )
                    try:
                        curr_log = core_v1.read_namespaced_pod_log(
                            name=p_name,
                            namespace=namespace,
                            container="doris-backup",
                            tail_lines=safe_tail,
                        )
                        if curr_log:
                            header = f"=== Pod {p_name} (phase={phase}) ==="
                            sections.append(f"{header}\n{curr_log.rstrip()}")
                    except Exception as exc:
                        logger.debug(
                            "Could not read container log for pod '%s': %s",
                            p_name,
                            exc,
                        )
                return resolved_bkp_id, names, (names[0] if names else None), sections

            backup_id, pod_names, primary_pod, log_sections = await asyncio.to_thread(
                _read_job_logs
            )
            if log_sections:
                source = "kubernetes"
        except FileNotFoundError:
            raise
        except Exception as exc:
            logger.warning(
                "Could not read Kubernetes pod logs for Doris backup job '%s': %s",
                safe_job,
                exc,
            )

        combined_logs = "\n\n".join(log_sections)

        # Fallback to S3 manifest logs if K8s pods are no longer present or returned no output.
        if not combined_logs and model.s3_storage_id and model.backup_destination:
            candidate_ids = []
            if backup_id:
                candidate_ids.append(backup_id)
            prefix = f"{model.name}-bkp-"
            if safe_job.startswith(prefix):
                derived = safe_job[len(prefix) :]
                if derived and derived not in candidate_ids:
                    candidate_ids.append(derived)
            if candidate_ids:
                try:
                    s3_info = await self._resolve_s3_details(
                        model.s3_storage_id, model.backup_destination
                    )
                    if s3_info.get("access_key"):
                        secrets_to_redact.append(s3_info["access_key"])
                    if s3_info.get("secret_key"):
                        secrets_to_redact.append(s3_info["secret_key"])
                    s3_client = build_s3_client(s3_info["storage"])
                    for cid in candidate_ids:
                        try:
                            manifest = await asyncio.to_thread(
                                get_s3_manifest,
                                s3_client,
                                s3_info["bucket"],
                                s3_info["prefix"],
                                model.name,
                                cid,
                            )
                        except ValueError:
                            continue
                        if manifest and manifest.get("logs"):
                            combined_logs = str(manifest["logs"])
                            backup_id = manifest.get("backup_id") or cid
                            source = "s3_manifest"
                            break
                except Exception as exc:
                    logger.warning(
                        "Failed to read fallback S3 backup manifest logs for job '%s': %s",
                        safe_job,
                        exc,
                    )

        sanitized = sanitize_log_text(combined_logs, secrets=secrets_to_redact)
        if len(sanitized) > max_chars:
            sanitized = sanitized[-max_chars:]
            truncated = True

        return {
            "job_name": safe_job,
            "backup_id": backup_id,
            "source": source,
            "pod_name": primary_pod,
            "pods": pod_names,
            "logs": sanitized,
            "truncated": truncated,
        }

    async def list_databases(self, model: DorisPlatform) -> list[str]:
        """List non-system user databases from a Ready Doris FE pod."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        admin_pass = _decrypt_or_raw(model.admin_password)

        def _query() -> list[str]:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            out = exec_doris_sql_in_fe_pod(
                core_v1, namespace, model.name, admin_pass, "SHOW DATABASES;"
            )
            dbs: list[str] = []
            for row in parse_tsv_rows(out):
                db_name = (next(iter(row.values()), "") or "").strip()
                if db_name and db_name.lower() not in SYSTEM_DATABASES:
                    dbs.append(db_name)
            return sorted(dbs)

        return await asyncio.to_thread(_query)

    async def ensure_backup_repository(
        self,
        model: DorisPlatform,
        *,
        s3_storage_id: int,
        backup_destination: str,
        repo_name: str,
        read_only: bool = False,
        force_recreate: bool = False,
    ) -> dict[str, Any]:
        """Create or verify a Doris S3 repository on the target cluster FE pod."""
        s3_info = await self._resolve_s3_details(s3_storage_id, backup_destination)
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        admin_pass = _decrypt_or_raw(model.admin_password)
        safe_repo = validate_identifier(repo_name, "repository name")

        def _configure() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            rows = parse_tsv_rows(
                exec_doris_sql_in_fe_pod(
                    core_v1, namespace, model.name, admin_pass, "SHOW REPOSITORIES;"
                )
            )
            existing = next((r for r in rows if r.get("RepoName") == safe_repo), None)
            if existing:
                same_loc = (existing.get("Location") or "").rstrip("/") == s3_info["location"]
                same_mode = ((existing.get("IsReadOnly") or "").lower() == "true") == read_only
                if same_loc and same_mode and not force_recreate:
                    return {"repo_name": safe_repo, "created": False}
                exec_doris_sql_in_fe_pod(
                    core_v1,
                    namespace,
                    model.name,
                    admin_pass,
                    f"DROP REPOSITORY `{safe_repo}`;",
                )
            create_sql = build_create_repository_sql(
                safe_repo,
                s3_info["location"],
                s3_info["endpoint"],
                s3_info["region"],
                s3_info["access_key"],
                s3_info["secret_key"],
                read_only=read_only,
                use_path_style=s3_info["use_path_style"],
            )
            exec_doris_sql_in_fe_pod(
                core_v1, namespace, model.name, admin_pass, create_sql
            )
            return {"repo_name": safe_repo, "created": True}

        return await asyncio.to_thread(_configure)

    async def start_restore(
        self,
        source_model: DorisPlatform,
        *,
        target_mode: str,
        backup_id: str,
        target_doris_id: int | None = None,
        target_name: str | None = None,
        target_title: str | None = None,
        target_project_id: int | None = None,
        fe_replicas: int | None = None,
        be_replicas: int | None = None,
        fe_storage_size: str | None = None,
        be_storage_size: str | None = None,
        databases: list[str] | None = None,
        replication_num: int | None = None,
        override_s3_storage_id: int | None = None,
        override_backup_destination: str | None = None,
        deploy: bool = True,
    ) -> dict[str, Any]:
        """Validate inputs and enqueue a crash-resilient native Doris SQL restore workflow."""
        if target_mode not in ("same_cluster", "existing_cluster", "new_cluster"):
            raise ValueError(
                "target_mode must be one of: same_cluster, existing_cluster, new_cluster"
            )

        safe_backup_id = validate_backup_id(backup_id)
        s3_storage_id = override_s3_storage_id or source_model.s3_storage_id
        backup_destination = (
            override_backup_destination.strip()
            if override_backup_destination and override_backup_destination.strip()
            else source_model.backup_destination
        )
        if not s3_storage_id or not backup_destination:
            raise ValueError(
                "S3 storage and backup destination are required to locate the backup manifest."
            )

        s3_info = await self._resolve_s3_details(s3_storage_id, backup_destination)
        s3_client = build_s3_client(s3_info["storage"])
        manifest = await asyncio.to_thread(
            get_s3_manifest,
            s3_client,
            s3_info["bucket"],
            s3_info["prefix"],
            source_model.name,
            safe_backup_id,
        )
        if not manifest:
            raise FileNotFoundError(f"Backup snapshot '{safe_backup_id}' not found")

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
                f"No restorable completed databases found in backup '{safe_backup_id}'."
            )

        user = await get_current_user(self.request, self.session) if settings.enable_auth else None
        triggered_by = getattr(user, "email", None) or getattr(user, "username", None)

        if target_mode == "same_cluster":
            target_model = source_model
            target_state = await self.platform_state(target_model)
            if not target_state or not target_state.active or target_state.status != "online":
                raise ValueError(
                    f"Target Doris cluster '{target_model.name}' must be active and online."
                )
            existing_rs = (target_state.extra_data or {}).get("restore_state")
            if isinstance(existing_rs, dict) and existing_rs.get("status") == "in_progress":
                raise ValueError(
                    f"A restore workflow is already in progress on '{target_model.name}'."
                )
            repo_name = str(
                manifest.get("repo_name") or repository_name_for(source_model.name)
            )
            cleanup_repo = False
        elif target_mode == "existing_cluster":
            if not target_doris_id:
                raise ValueError("target_doris_id is required when target_mode is existing_cluster")
            target_model = await self.get(target_doris_id)
            if user and not user.is_superadmin:
                target_project = await self.session.get(Project, target_model.project_id)
                if not await has_permission(
                    self.request,
                    self.get_permission("execute"),
                    context=target_project,
                    user=user,
                    session=self.session,
                ):
                    raise PermissionError("Missing execute permission on target Doris cluster project")
            target_state = await self.platform_state(target_model)
            if not target_state or not target_state.active or target_state.status != "online":
                raise ValueError(
                    f"Target Doris cluster '{target_model.name}' must be active and online."
                )
            existing_rs = (target_state.extra_data or {}).get("restore_state")
            if isinstance(existing_rs, dict) and existing_rs.get("status") == "in_progress":
                raise ValueError(
                    f"A restore workflow is already in progress on '{target_model.name}'."
                )
            source_repo = str(
                manifest.get("repo_name") or repository_name_for(source_model.name)
            )
            repo_name = source_repo
            cleanup_repo = target_model.id != source_model.id
        else:
            clean_name = (target_name or "").strip()
            if not clean_name:
                raise ValueError("target_name is required when target_mode is new_cluster")
            if len(clean_name) > 32:
                raise ValueError("target_name cannot exceed 32 characters")
            dest_project_id = target_project_id or source_model.project_id
            if user and not user.is_superadmin:
                target_project = await self.session.get(Project, dest_project_id)
                if not await has_permission(
                    self.request,
                    self.get_permission("create"),
                    context=target_project,
                    user=user,
                    session=self.session,
                ):
                    raise PermissionError("Missing create permission on target project")
                if deploy and not await has_permission(
                    self.request,
                    self.get_permission("execute"),
                    context=target_project,
                    user=user,
                    session=self.session,
                ):
                    raise PermissionError("Missing execute permission on target project")

            new_cluster = DorisPlatform(
                name=clean_name,
                title=(target_title or "").strip()
                or f"{source_model.title or source_model.name} (Restored)",
                project_id=dest_project_id,
                fe_replicas=fe_replicas or source_model.fe_replicas,
                be_replicas=be_replicas or source_model.be_replicas,
                fe_storage_size=(fe_storage_size or "").strip() or source_model.fe_storage_size,
                be_storage_size=(be_storage_size or "").strip() or source_model.be_storage_size,
                fe_cpu_request=source_model.fe_cpu_request,
                fe_cpu_limit=source_model.fe_cpu_limit,
                fe_mem_request=source_model.fe_mem_request,
                fe_mem_limit=source_model.fe_mem_limit,
                fe_jvm_xms_gb=source_model.fe_jvm_xms_gb,
                fe_jvm_xmx_gb=source_model.fe_jvm_xmx_gb,
                fe_jvm_extra_opts=source_model.fe_jvm_extra_opts or "-XX:+UseG1GC",
                be_cpu_request=source_model.be_cpu_request,
                be_cpu_limit=source_model.be_cpu_limit,
                be_mem_request=source_model.be_mem_request,
                be_mem_limit=source_model.be_mem_limit,
                be_mem_limit_pct=source_model.be_mem_limit_pct or 80,
                be_max_compaction_threads=source_model.be_max_compaction_threads or 4,
                fe_cluster_role=source_model.fe_cluster_role,
                fe_deployment_method=source_model.fe_deployment_method,
                be_cluster_role=source_model.be_cluster_role,
                be_deployment_method=source_model.be_deployment_method,
                enable_backup=False,
                restored_from_id=source_model.id,
            )
            target_model = await self.create(new_cluster)
            if not deploy:
                return {
                    "target": await self.post_process_model(target_model),
                    "restore_state": None,
                }
            target_state = await self.platform_state(target_model)
            if not target_state:
                target_state = DorisPlatformState(
                    platform_id=target_model.id,
                    active=True,
                    status="pending",
                    message="Queued for restore deployment",
                    extra_data={},
                )
                self.session.add(target_state)
                await self.session.flush()
            repo_name = str(
                manifest.get("repo_name") or repository_name_for(source_model.name)
            )
            cleanup_repo = True

        effective_rep = replication_num or min(3, target_model.be_replicas)
        if effective_rep < 1 or effective_rep > target_model.be_replicas:
            raise ValueError(
                f"replication_num must be between 1 and target BE replicas ({target_model.be_replicas})"
            )

        restore_state = build_doris_restore_state(
            source_id=source_model.id,
            source_name=source_model.name,
            target_id=target_model.id,
            target_name=target_model.name,
            target_mode=target_mode,
            backup_id=safe_backup_id,
            repo_name=repo_name,
            backup_destination=s3_info["location"],
            s3_storage_id=s3_storage_id,
            databases=selected_entries,
            replication_num=effective_rep,
            cleanup_repo=cleanup_repo,
        )
        run = await create_task_run(
            self.session,
            task_type="doris_restore",
            resource_type="doris",
            resource_id=target_model.id,
            related_resource_type="doris",
            related_resource_id=source_model.id,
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
            "target": await self.post_process_model(target_model),
            "restore_state": restore_state,
        }

    async def resume_restore(self, model: DorisPlatform) -> dict[str, Any]:
        """Reset a failed or interrupted Doris restore workflow and trigger immediate recovery."""
        state = await self.platform_state(model)
        if not state or not isinstance(state.extra_data, dict):
            raise ValueError(f"No restore workflow found for Doris cluster '{model.name}'.")
        restore_state = dict(state.extra_data.get("restore_state") or {})
        if not restore_state or restore_state.get("status") not in ("in_progress", "error"):
            raise ValueError(
                f"Restore workflow for '{model.name}' is not in progress or failed."
            )

        now = ts_now().isoformat()
        steps = [dict(s) for s in (restore_state.get("steps") or [])]
        for step in steps:
            if step.get("status") == "failed":
                step["status"] = "pending"
                step["message"] = "Queued for retry"
                step["updated_at"] = now
        restore_state["steps"] = steps
        restore_state["status"] = "in_progress"
        restore_state["error"] = None
        restore_state["completed_at"] = None
        restore_state["updated_at"] = now

        extra = dict(state.extra_data or {})
        extra["restore_state"] = restore_state
        state.extra_data = extra
        flag_modified(state, "extra_data")
        self.session.add(state)
        await sync_task_run(
            self.session,
            restore_state.get("run_id"),
            status="in_progress",
            steps=steps,
            context=restore_state.get("context"),
            error=None,
        )
        await self.session.flush()

        celery_app.send_task(
            "citadel.tasks.doris_backup_tasks.recover_stuck_doris_restore_tasks",
            kwargs={"stale_seconds": 0},
        )
        return restore_state

    async def restart_service(self, model: DorisPlatform) -> dict:
        """Trigger a rolling restart of Doris FE and BE StatefulSets."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            apps_api = client.AppsV1Api(k8s_client)
            restarted: list[str] = []

            try:
                stateful_sets = apps_api.list_namespaced_stateful_set(namespace=namespace)
                for sts in stateful_sets.items:
                    if sts.metadata and sts.metadata.name and sts.metadata.name.startswith(f"{model.name}-"):
                        self._patch_workload_restarted_at(
                            apps_api, namespace, "StatefulSet", sts.metadata.name, restarted_at
                        )
                        restarted.append(f"StatefulSet/{sts.metadata.name}")
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart Doris cluster {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")

            if not restarted:
                raise RuntimeError(
                    f"No restartable workloads found for {model.name} in namespace {namespace}"
                )

            logger.info(f"Triggered rolling restart for {model.name}: {restarted}")
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)

    async def overview_spec(self, model: DorisPlatform) -> ServiceOverviewSpec:
        """Return Doris operator selectors for coupled Doris overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"app.doris.cluster={model.name}",
                f"job-name={model.name}-auth-init",
                f"{DORIS_BACKUP_CLUSTER_LABEL}={model.name}",
            ],
            service_label_selectors=[f"app.doris.ownerreference/name={model.name}"],
            service_names=[
                f"{model.name}-fe-service",
                f"{model.name}-fe-internal",
                f"{model.name}-be-service",
                f"{model.name}-be-internal",
                f"{model.name}-mysql-lb",
            ],
            pvc_label_selectors=[
                f"app.doris.cluster={model.name}",
                f"app.doris.ownerreference/name={model.name}-be",
                f"app.doris.ownerreference/name={model.name}-fe",
            ],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
