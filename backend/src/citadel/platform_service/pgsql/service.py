# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.platform_service.base import (
    PlatformBase,
    PlatformService,
)
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.fw.service import VALIDATION_MODE
from sqlmodel import Field
from typing import Any, Optional, Literal
from pydantic import field_validator, ValidationError, model_validator
from citadel.fw.exc import FieldValidationError
from copy import deepcopy
from datetime import datetime, timezone
import base64
import logging
import os
import asyncio
import tempfile
from kubernetes import client, config
from sqlalchemy.orm.attributes import flag_modified
import yaml
from citadel.celery_app import app as celery_app
from citadel.service.s3_storage import S3StorageService
from citadel.crypto import encrypt_password, decrypt_password
from citadel.fw.model import ts_now

from .state import PgSqlState

logger = logging.getLogger(__name__)


from .model import PgSqlPlatform, PgSqlPlatformState


class PgSqlPlatformService(PlatformService[PgSqlPlatform]):
    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[PgSqlPlatformState] = PgSqlPlatformState

    @classmethod
    def model_class(cls) -> type[PgSqlPlatform]:
        return PgSqlPlatform

    @classmethod
    def service_path(cls) -> str:
        return "/platform/pgsql"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Hide recovery bootstrap and internal DR fields from standard create and edit forms."""
        return [
            *super().internal_fields(),
            "restore_source_cluster",
            "restore_backup_destination",
            "restore_s3_storage_id",
            "restore_backup_id",
            "restore_target_time",
            "promoted_from_id",
        ]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for PostgreSQL cluster configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity, project assignment, and description.",
                "order": 0,
                "fields": ["project_id", "name", "title", "description"],
            },
            {
                "id": "resources",
                "label": "Resources & Scaling",
                "description": "Replica count, CPU/memory allocations, and Kubernetes placement.",
                "order": 1,
                "fields": ["cluster_role", "deployment_method"],
            },
            {
                "id": "storage",
                "label": "Storage",
                "description": "Persistent volume size for PostgreSQL data.",
                "order": 2,
            },
            {
                "id": "backup",
                "label": "Backup",
                "description": "Scheduled Barman Cloud object store backups.",
                "order": 3,
            },
            {
                "id": "networking",
                "label": "Networking & Pooling",
                "description": "PgBouncer connection pooling and external LoadBalancer exposure.",
                "order": 4,
            },
            {
                "id": "replication",
                "label": "DR Replication",
                "description": "Configure this cluster as a Disaster Recovery (DR) replica of an existing PostgreSQL primary.",
                "order": 5,
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            **super().widgets(),
            **cls.placement_widgets(order_base=5.0, fieldset="resources"),
            "instances": {
                "order": 10,
                "type": "range",
                "min": 1,
                "max": 9,
                "step": 2,
                "fieldset": "resources",
            },
            "cpu_request": {
                "order": 11,
                "type": "range",
                "min": 0.5,
                "max": 16,
                "step": 0.5,
                "fieldset": "resources",
            },
            "cpu_limit": {
                "order": 12,
                "type": "range",
                "min": 0.5,
                "max": 16,
                "step": 0.5,
                "fieldset": "resources",
            },
            "mem_request": {
                "order": 13,
                "type": "range",
                "min": 1,
                "max": 64,
                "step": 1,
                "label": "Memory Request (Gi)",
                "fieldset": "resources",
            },
            "mem_limit": {
                "order": 14,
                "type": "range",
                "min": 1,
                "max": 64,
                "step": 1,
                "label": "Memory Limit (Gi)",
                "fieldset": "resources",
            },
            "pg_shared_buffers": {
                "order": 14.1,
                "label": "Shared Buffers",
                "fieldset": "resources",
            },
            "pg_effective_cache_size": {
                "order": 14.2,
                "label": "Effective Cache Size",
                "fieldset": "resources",
            },
            "pg_work_mem": {
                "order": 14.3,
                "label": "Work Mem",
                "fieldset": "resources",
            },
            "pg_maintenance_work_mem": {
                "order": 14.4,
                "label": "Maintenance Work Mem",
                "fieldset": "resources",
            },
            "pg_max_connections": {
                "order": 14.5,
                "type": "range",
                "min": 20,
                "max": 1000,
                "step": 10,
                "label": "Max Connections",
                "fieldset": "resources",
            },
            "storage_size": {"order": 15, "fieldset": "storage"},
            "enable_backup": {"order": 16, "type": "boolean", "fieldset": "backup"},
            "backup_schedule": {
                "order": 17,
                "label": "Backup Schedule (Cron)",
                "fieldset": "backup",
            },
            "backup_destination": {
                "order": 18,
                "label": "Backup S3 Location",
                "type": "s3-location",
                "scheme": "s3",
                "path_label": "Backup Path",
                "path_placeholder": "e.g. pgsql/backups",
                "fieldset": "backup",
                "column_span": 2,
                "storage_field": "s3_storage_id",
                "merged_fields": ["s3_storage_id"],
            },
            "backup_retention_policy": {"order": 19, "fieldset": "backup"},
            "backup_encryption": {
                "order": 19.5,
                "label": "Backup Encryption",
                "type": "select",
                "options": [
                    {"label": "None (Disabled)", "value": ""},
                    {"label": "AES256 (SSE-S3)", "value": "AES256"},
                    {"label": "AWS KMS (SSE-KMS)", "value": "aws:kms"},
                ],
                "fieldset": "backup",
            },
            "s3_storage_id": {"order": 20, "fieldset": "backup"},
            "pgbouncer_pool_mode": {
                "order": 25,
                "label": "PgBouncer Pool Mode",
                "type": "select",
                "options": [
                    {"label": "Transaction (recommended)", "value": "transaction"},
                    {"label": "Session", "value": "session"},
                    {"label": "Statement", "value": "statement"},
                ],
                "fieldset": "networking",
            },
            "pgbouncer_pool_size": {
                "order": 26,
                "label": "PgBouncer Pool Size",
                "type": "range",
                "min": 10,
                "max": 500,
                "step": 10,
                "fieldset": "networking",
            },
            "enable_loadbalancer": {
                "order": 27,
                "type": "boolean",
                "label": "Enable Load Balancer",
                "fieldset": "networking",
            },
            "is_replica": {
                "order": 30,
                "type": "boolean",
                "label": "Deploy as DR Replica",
                "fieldset": "replication",
            },
            "replica_source_id": {
                "order": 31,
                "label": "Source Primary Cluster",
                "type": "relationship",
                "endpoint": "/api/v1/platform/pgsql",
                "field": "id",
                "fieldset": "replication",
            },
            "replication_mode": {
                "order": 32,
                "label": "Replication Mode",
                "type": "select",
                "options": [
                    {"label": "Object Store (S3 / Barman WAL)", "value": "object_store"},
                    {"label": "Direct Streaming (pg_basebackup / Cilium)", "value": "streaming"},
                    {"label": "Hybrid (Streaming + S3 WAL Fallback)", "value": "hybrid"},
                ],
                "fieldset": "replication",
            },
            "replica_source_host": {
                "order": 33,
                "label": "Source Host Override (Optional)",
                "placeholder": "Auto-resolved (<primary>-rw.<ns>.svc.cluster.local)",
                "fieldset": "replication",
            },
            "replica_source_port": {
                "order": 34,
                "label": "Source Port",
                "fieldset": "replication",
            },
        }

    async def template_vars(self, model: PgSqlPlatform) -> dict:
        vars = model.model_dump()
        self.populate_scheduling_vars(
            model, vars, pod_labels={"cnpg.io/cluster": model.name}
        )

        # Resolve namespace
        vars["namespace"] = await self._resolve_namespace(model)

        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "pgsql", "main", "ghcr.io/dataxera/citadel/charts", "pgsql", "0.1.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version

        # Parse image catalog and version from model
        image_resolved, tag_resolved = await self.resolve_image(
            model, "pgsql", "ghcr.io/cloudnative-pg/postgresql:18.4"
        )
        vars["image_name"] = f"{image_resolved}:{tag_resolved}"
        if tag_resolved.isdigit():
            vars["image_catalog_name"] = image_resolved
            vars["image_major_version"] = int(tag_resolved)
        else:
            vars["image_catalog_name"] = "default"
            vars["image_major_version"] = 18

        pgbouncer_img, pgbouncer_tag = await self.resolve_image(
            model, "pgsql", "ghcr.io/cloudnative-pg/pgbouncer", "1.25.1", image_key="pgbouncer"
        )
        vars["pgbouncer_image"] = f"{pgbouncer_img}:{pgbouncer_tag}"


        if model.backup_destination:
            stripped = model.backup_destination.removeprefix("s3://")
            bucket, _, path = stripped.partition("/")
            vars["backup_bucket"] = bucket
            vars["backup_path"] = f"/{path}" if path else "/"

        if model.s3_storage_id:
            s3_svc = S3StorageService(self.request, self.session)
            s3_storage = await s3_svc.get(model.s3_storage_id)
            vars["s3_region"] = s3_storage.region
            vars["s3_access_key"] = s3_storage.access_key
            vars["s3_endpoint_url"] = s3_storage.endpoint_url
            if s3_storage.secret_key:
                try:
                    vars["s3_secret_key"] = decrypt_password(s3_storage.secret_key)
                except Exception:
                    vars["s3_secret_key"] = s3_storage.secret_key

        if model.restore_s3_storage_id:
            s3_svc = S3StorageService(self.request, self.session)
            restore_s3 = await s3_svc.get(model.restore_s3_storage_id)
            vars["restore_s3_region"] = restore_s3.region
            vars["restore_s3_access_key"] = restore_s3.access_key
            vars["restore_s3_endpoint_url"] = restore_s3.endpoint_url
            if restore_s3.secret_key:
                try:
                    vars["restore_s3_secret_key"] = decrypt_password(
                        restore_s3.secret_key
                    )
                except Exception:
                    vars["restore_s3_secret_key"] = restore_s3.secret_key

        if model.is_replica and model.replica_source_id:
            source_model = await self.get(model.replica_source_id)
            vars["replica_source_cluster"] = source_model.name
            source_ns = await self._resolve_namespace(source_model)
            vars["replica_source_host"] = (
                model.replica_source_host
                or f"{source_model.name}-rw.{source_ns}.svc.cluster.local"
            )
            vars["replica_source_port"] = model.replica_source_port or 5432

            if model.replication_mode in ("object_store", "hybrid"):
                if not source_model.backup_destination:
                    raise ValueError(
                        f"Source primary '{source_model.name}' must have a backup destination configured for {model.replication_mode} replication."
                    )
                vars["replica_backup_destination"] = source_model.backup_destination
                if source_model.s3_storage_id:
                    s3_svc = S3StorageService(self.request, self.session)
                    rep_s3 = await s3_svc.get(source_model.s3_storage_id)
                    vars["replica_s3_region"] = rep_s3.region
                    vars["replica_s3_access_key"] = rep_s3.access_key
                    vars["replica_s3_endpoint_url"] = rep_s3.endpoint_url
                    if rep_s3.secret_key:
                        try:
                            vars["replica_s3_secret_key"] = decrypt_password(
                                rep_s3.secret_key
                            )
                        except Exception:
                            vars["replica_s3_secret_key"] = rep_s3.secret_key

            if model.replication_mode in ("streaming", "hybrid"):
                tls_bundle = await self._fetch_primary_replication_tls(source_model)
                vars["replica_tls_ca_crt"] = tls_bundle.get("ca.crt")
                vars["replica_tls_crt"] = tls_bundle.get("tls.crt")
                vars["replica_tls_key"] = tls_bundle.get("tls.key")

        return vars

    async def _fetch_primary_replication_tls(
        self, source_model: PgSqlPlatform
    ) -> dict[str, str]:
        """Fetch CA and streaming_replica client TLS secrets from the primary cluster."""
        source_kubeconfig = await self.kubeconfig(source_model)
        source_ns = await self._resolve_namespace(source_model)

        def _fetch() -> dict[str, str]:
            k8s_client = self._build_k8s_client(source_kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            result: dict[str, str] = {}
            ca_certs: list[str] = []

            # Server TLS CA is in <name>-tls (cert-manager); CNPG internal CA is in <name>-ca
            for secret_name in (f"{source_model.name}-tls", f"{source_model.name}-ca"):
                try:
                    ca_secret = core_v1.read_namespaced_secret(
                        name=secret_name, namespace=source_ns
                    )
                    if ca_secret.data and "ca.crt" in ca_secret.data:
                        pem = base64.b64decode(ca_secret.data["ca.crt"]).decode("utf-8").strip()
                        if pem and pem not in ca_certs:
                            ca_certs.append(pem)
                except Exception as exc:
                    logger.debug(
                        f"Could not read CA secret {secret_name} in {source_ns}: {exc}"
                    )

            if ca_certs:
                result["ca.crt"] = "\n".join(ca_certs) + "\n"

            try:
                rep_secret = core_v1.read_namespaced_secret(
                    name=f"{source_model.name}-replication", namespace=source_ns
                )
                if rep_secret.data:
                    if "tls.crt" in rep_secret.data:
                        result["tls.crt"] = base64.b64decode(
                            rep_secret.data["tls.crt"]
                        ).decode("utf-8")
                    if "tls.key" in rep_secret.data:
                        result["tls.key"] = base64.b64decode(
                            rep_secret.data["tls.key"]
                        ).decode("utf-8")
            except Exception as exc:
                logger.warning(
                    f"Could not read replication TLS secret {source_model.name}-replication in {source_ns}: {exc}"
                )
            return result

        try:
            return await asyncio.to_thread(_fetch)
        except Exception as exc:
            logger.warning(
                f"Failed to fetch primary replication TLS secrets for {source_model.name}: {exc}"
            )
            return {}

    async def restart_service(self, model: PgSqlPlatform) -> dict:
        """Trigger a rolling restart of the CNPG Cluster and pooler Deployments."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            apps_api = client.AppsV1Api(k8s_client)
            restarted: list[str] = []

            try:
                custom_api.patch_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="clusters",
                    name=model.name,
                    body={
                        "metadata": {
                            "annotations": {
                                "kubectl.kubernetes.io/restartedAt": restarted_at
                            }
                        }
                    },
                )
                restarted.append(f"Cluster/{model.name}")

                poolers = apps_api.list_namespaced_deployment(
                    namespace=namespace,
                    label_selector=f"cnpg.io/cluster={model.name}",
                )
                for dep in poolers.items:
                    if dep.metadata and dep.metadata.name:
                        self._patch_workload_restarted_at(
                            apps_api, namespace, "Deployment", dep.metadata.name, restarted_at
                        )
                        restarted.append(f"Deployment/{dep.metadata.name}")
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart PostgreSQL cluster {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")

            logger.info(f"Triggered rolling restart for {model.name}: {restarted}")
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)

    async def overview_spec(self, model: PgSqlPlatform) -> ServiceOverviewSpec:
        """Return CNPG and PgBouncer Kubernetes selectors for PostgreSQL overview."""
        pooler_name = f"{model.name}-pooler-{'ro' if (model.is_replica and model.instances > 1) else 'rw'}"
        service_names = [
            f"{model.name}-rw",
            f"{model.name}-ro",
            f"{model.name}-r",
            pooler_name,
        ]
        if model.enable_loadbalancer:
            service_names.append(f"{model.name}-pgbouncer-lb")

        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"cnpg.io/cluster={model.name}",
                f"cnpg.io/poolerName={pooler_name}",
            ],
            service_names=service_names,
            pvc_label_selectors=[f"cnpg.io/cluster={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name, pooler_name],
        )

    @staticmethod
    def _serialize_backup(item: dict[str, Any]) -> dict[str, Any]:
        """Convert a CNPG Backup custom resource into an API-friendly dictionary."""
        metadata = item.get("metadata") or {}
        spec = item.get("spec") or {}
        status = item.get("status") or {}
        owners = metadata.get("ownerReferences") or []
        is_scheduled = any(o.get("kind") == "ScheduledBackup" for o in owners)
        return {
            "name": metadata.get("name"),
            "namespace": metadata.get("namespace"),
            "creation_timestamp": metadata.get("creationTimestamp"),
            "cluster_name": (spec.get("cluster") or {}).get("name"),
            "method": spec.get("method", "barmanObjectStore"),
            "trigger_type": "scheduled" if is_scheduled else "manual",
            "phase": status.get("phase") or "pending",
            "backup_id": status.get("backupId"),
            "backup_name": status.get("backupName") or metadata.get("name"),
            "started_at": status.get("startedAt"),
            "stopped_at": status.get("stoppedAt"),
            "begin_wal": status.get("beginWal"),
            "end_wal": status.get("endWal"),
            "begin_lsn": status.get("beginLSN"),
            "end_lsn": status.get("endLSN"),
            "destination_path": status.get("destinationPath"),
            "server_name": status.get("serverName"),
            "instance_id": status.get("instanceID"),
            "error": status.get("error"),
        }

    async def list_backups(self, model: PgSqlPlatform) -> dict[str, Any]:
        """List CNPG Backup CRs and ScheduledBackup status for this cluster."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _list() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)

            try:
                raw_backups = custom_api.list_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raw_backups = {"items": []}
                else:
                    raise RuntimeError(f"Failed to list backups: {exc.reason}") from exc

            backups = []
            for item in raw_backups.get("items") or []:
                cluster_ref = ((item.get("spec") or {}).get("cluster") or {}).get("name")
                if cluster_ref == model.name:
                    backups.append(self._serialize_backup(item))

            backups.sort(
                key=lambda b: b.get("started_at") or b.get("creation_timestamp") or "",
                reverse=True,
            )

            scheduled_backup = None
            try:
                sb = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="scheduledbackups",
                    name=f"{model.name}-scheduled-backup",
                )
                sb_meta = sb.get("metadata") or {}
                sb_spec = sb.get("spec") or {}
                sb_status = sb.get("status") or {}
                scheduled_backup = {
                    "name": sb_meta.get("name"),
                    "schedule": sb_spec.get("schedule"),
                    "suspend": bool(sb_spec.get("suspend", False)),
                    "last_check_time": sb_status.get("lastCheckTime"),
                    "last_schedule_time": sb_status.get("lastScheduleTime"),
                    "next_schedule_time": sb_status.get("nextScheduleTime"),
                }
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    logger.warning(
                        f"Failed to read ScheduledBackup for {model.name}: {exc}"
                    )

            return {
                "backups": backups,
                "scheduled_backup": scheduled_backup,
            }

        return await asyncio.to_thread(_list)

    async def get_backup(self, model: PgSqlPlatform, backup_name: str) -> dict[str, Any]:
        """Fetch details of a single CNPG Backup CR belonging to this cluster."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _get() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                item = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                    name=backup_name,
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raise FileNotFoundError(
                        f"Backup '{backup_name}' not found"
                    ) from exc
                raise RuntimeError(f"Failed to fetch backup: {exc.reason}") from exc

            cluster_ref = ((item.get("spec") or {}).get("cluster") or {}).get("name")
            if cluster_ref != model.name:
                raise ValueError(
                    f"Backup '{backup_name}' does not belong to cluster '{model.name}'"
                )
            return self._serialize_backup(item)

        return await asyncio.to_thread(_get)

    async def trigger_backup(
        self, model: PgSqlPlatform, backup_name: str | None = None
    ) -> dict[str, Any]:
        """Create an on-demand CNPG Backup CR using barmanObjectStore."""
        if model.is_replica:
            raise ValueError(
                "Cannot trigger backups on a DR replica cluster before promotion."
            )
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        if backup_name:
            name = backup_name.strip()
            if not name:
                name = f"backup-{datetime.now(tz=timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        else:
            name = f"backup-{datetime.now(tz=timezone.utc).strftime('%Y%m%d-%H%M%S')}"

        def _create() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            backup_body = {
                "apiVersion": "postgresql.cnpg.io/v1",
                "kind": "Backup",
                "metadata": {"name": name, "namespace": namespace},
                "spec": {
                    "method": "barmanObjectStore",
                    "cluster": {"name": model.name},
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
                logger.info(f"Triggered backup {name} for cluster {model.name}")
                return {"status": "success", "backup_name": name}
            except client.exceptions.ApiException as exc:
                logger.error(f"Failed to trigger backup: {exc}")
                raise RuntimeError(f"Failed to trigger backup: {exc.reason}") from exc

        return await asyncio.to_thread(_create)

    async def delete_backup(
        self, model: PgSqlPlatform, backup_name: str
    ) -> dict[str, Any]:
        """Delete a CNPG Backup CR after verifying it belongs to this cluster."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _delete() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                item = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                    name=backup_name,
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raise FileNotFoundError(
                        f"Backup '{backup_name}' not found"
                    ) from exc
                raise RuntimeError(f"Failed to read backup: {exc.reason}") from exc

            cluster_ref = ((item.get("spec") or {}).get("cluster") or {}).get("name")
            if cluster_ref != model.name:
                raise ValueError(
                    f"Backup '{backup_name}' does not belong to cluster '{model.name}'"
                )

            try:
                custom_api.delete_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                    name=backup_name,
                )
            except client.exceptions.ApiException as exc:
                raise RuntimeError(f"Failed to delete backup: {exc.reason}") from exc

            logger.info(f"Deleted Backup CR {backup_name} for cluster {model.name}")
            return {"status": "success", "backup_name": backup_name}

        return await asyncio.to_thread(_delete)

    async def restore_from_backup(
        self,
        source_model: PgSqlPlatform,
        *,
        target_name: str,
        target_title: str | None = None,
        target_project_id: int | None = None,
        backup_name: str | None = None,
        backup_id: str | None = None,
        target_time: str | None = None,
        instances: int | None = None,
        storage_size: str | None = None,
        deploy: bool = True,
    ) -> PgSqlPlatform:
        """Provision a new PgSqlPlatform cluster bootstrapped from a backup or PITR timestamp."""
        if not source_model.backup_destination:
            raise ValueError(
                "Source cluster does not have a backup destination configured."
            )

        clean_target_name = target_name.strip()
        if not clean_target_name:
            raise ValueError("Target cluster name is required.")
        if len(clean_target_name) > 32:
            raise ValueError("Target cluster name cannot be longer than 32 characters.")

        resolved_backup_id = backup_id
        if backup_name and not resolved_backup_id:
            backup_info = await self.get_backup(source_model, backup_name)
            resolved_backup_id = backup_info.get("backup_id")

        new_cluster = PgSqlPlatform(
            project_id=target_project_id or source_model.project_id,
            name=clean_target_name,
            title=target_title or f"{source_model.title or source_model.name} (Restored)",
            description=f"Restored from {source_model.name}"
            + (f" ({backup_name})" if backup_name else ""),
            instances=instances or source_model.instances,
            storage_size=storage_size or source_model.storage_size,
            cpu_request=source_model.cpu_request,
            cpu_limit=source_model.cpu_limit,
            mem_request=source_model.mem_request,
            mem_limit=source_model.mem_limit,
            pg_shared_buffers=source_model.pg_shared_buffers,
            pg_effective_cache_size=source_model.pg_effective_cache_size,
            pg_work_mem=source_model.pg_work_mem,
            pg_maintenance_work_mem=source_model.pg_maintenance_work_mem,
            pg_max_connections=source_model.pg_max_connections,
            pgbouncer_pool_mode=source_model.pgbouncer_pool_mode,
            pgbouncer_pool_size=source_model.pgbouncer_pool_size,
            enable_loadbalancer=source_model.enable_loadbalancer,
            cluster_role=source_model.cluster_role,
            deployment_method=source_model.deployment_method,
            restore_source_cluster=source_model.name,
            restore_backup_destination=source_model.backup_destination,
            restore_s3_storage_id=source_model.s3_storage_id,
            restore_backup_id=resolved_backup_id,
            restore_target_time=target_time,
        )

        created = await self.create(new_cluster)
        if deploy:
            await self.deploy(created)
        return created

    async def create_replica(
        self,
        source_model: PgSqlPlatform,
        *,
        target_name: str,
        target_title: str | None = None,
        target_project_id: int | None = None,
        replication_mode: str = "object_store",
        replica_source_host: str | None = None,
        replica_source_port: int = 5432,
        instances: int | None = None,
        storage_size: str | None = None,
        deploy: bool = True,
    ) -> PgSqlPlatform:
        """Provision a new PgSqlPlatform DR replica tracking an existing primary cluster."""
        if source_model.is_replica:
            raise ValueError(
                "Cannot create a DR replica from another DR replica; select a primary cluster."
            )
        if replication_mode in ("object_store", "hybrid") and not source_model.backup_destination:
            raise ValueError(
                f"Source cluster '{source_model.name}' does not have an S3 backup destination configured for {replication_mode} replication."
            )

        clean_target_name = target_name.strip()
        if not clean_target_name:
            raise ValueError("Target cluster name is required.")
        if len(clean_target_name) > 32:
            raise ValueError("Target cluster name cannot be longer than 32 characters.")

        replica_cluster = PgSqlPlatform(
            project_id=target_project_id or source_model.project_id,
            name=clean_target_name,
            title=target_title or f"{source_model.title or source_model.name} (DR Replica)",
            description=f"DR replica of {source_model.name} ({replication_mode})",
            instances=instances or source_model.instances,
            storage_size=storage_size or source_model.storage_size,
            cpu_request=source_model.cpu_request,
            cpu_limit=source_model.cpu_limit,
            mem_request=source_model.mem_request,
            mem_limit=source_model.mem_limit,
            pg_shared_buffers=source_model.pg_shared_buffers,
            pg_effective_cache_size=source_model.pg_effective_cache_size,
            pg_work_mem=source_model.pg_work_mem,
            pg_maintenance_work_mem=source_model.pg_maintenance_work_mem,
            pg_max_connections=source_model.pg_max_connections,
            pgbouncer_pool_mode=source_model.pgbouncer_pool_mode,
            pgbouncer_pool_size=source_model.pgbouncer_pool_size,
            enable_loadbalancer=source_model.enable_loadbalancer,
            cluster_role=source_model.cluster_role,
            deployment_method=source_model.deployment_method,
            enable_backup=False,
            is_replica=True,
            replica_source_id=source_model.id,
            replication_mode=replication_mode,
            replica_source_host=replica_source_host,
            replica_source_port=replica_source_port,
        )

        created = await self.create(replica_cluster)
        if deploy:
            await self.deploy(created)
        return created

    async def promote(self, model: PgSqlPlatform) -> PgSqlPlatform:
        """Promote a DR replica cluster into a standalone read-write primary cluster."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")

        model.promoted_from_id = model.replica_source_id
        model.is_replica = False
        model.replica_source_id = None
        model.replica_source_host = None
        await self.session.flush()
        await self.deploy(model)
        return model

    async def start_promote(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Enqueue a multi-step background DR promotion workflow."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")
        state = await self.platform_state(model)
        if not state or not state.active:
            raise ValueError(f"Cluster '{model.name}' must be active before promoting.")

        existing = (state.extra_data or {}).get("dr_state") or {}
        if existing.get("status") == "in_progress":
            raise ValueError("A DR workflow is already in progress for this cluster.")

        now = ts_now().isoformat()
        dr_state = {
            "operation": "promote",
            "status": "in_progress",
            "started_at": now,
            "updated_at": now,
            "completed_at": None,
            "error": None,
            "steps": [
                {
                    "key": "promote_cluster",
                    "label": "Update cluster spec & deploy standalone primary",
                    "status": "pending",
                    "message": "Queued",
                    "updated_at": now,
                    "attempts": 0,
                },
                {
                    "key": "wait_cluster_promoted",
                    "label": "Wait for CNPG cluster promotion & healthy primary",
                    "status": "pending",
                    "message": "Waiting for previous step",
                    "updated_at": now,
                    "attempts": 0,
                },
                {
                    "key": "verify_rw_pooler",
                    "label": "Verify read-write PgBouncer pooler readiness",
                    "status": "pending",
                    "message": "Waiting for previous step",
                    "updated_at": now,
                    "attempts": 0,
                },
            ],
        }
        platform_id = model.id
        extra = deepcopy(state.extra_data or {})
        extra["dr_state"] = dr_state
        state.extra_data = extra
        flag_modified(state, "extra_data")
        await self.session.commit()
        await self.session.refresh(model)
        celery_app.send_task(
            "citadel.tasks.pgsql_dr_tasks.execute_pgsql_dr_task",
            args=[platform_id],
        )
        return dr_state

    async def resume_dr(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Resume an interrupted or failed DR promote workflow."""
        state = await self.platform_state(model)
        if not state:
            raise ValueError(f"No state found for cluster '{model.name}'.")
        dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
        if not dr_state or dr_state.get("status") not in ("in_progress", "error"):
            raise ValueError("No interrupted or failed DR workflow to resume.")

        now = ts_now().isoformat()
        for step in dr_state.get("steps") or []:
            if step.get("status") == "failed":
                step["status"] = "pending"
                step["message"] = "Queued for retry"
                step["updated_at"] = now
        dr_state["status"] = "in_progress"
        dr_state["error"] = None
        dr_state["updated_at"] = now

        platform_id = model.id
        extra = deepcopy(state.extra_data or {})
        extra["dr_state"] = dr_state
        state.extra_data = extra
        flag_modified(state, "extra_data")
        await self.session.commit()
        await self.session.refresh(model)
        celery_app.send_task(
            "citadel.tasks.pgsql_dr_tasks.execute_pgsql_dr_task",
            args=[platform_id],
        )
        return dr_state



PgSqlPlatformService.with_state()(PgSqlState)

# Register the poller class
from .poller import PgSQLPoller
