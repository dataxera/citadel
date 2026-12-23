# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.platform_service.base import (
    PlatformBase,
    PlatformService,
)
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.fw.service import VALIDATION_MODE
from sqlmodel import Field, select
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.project.model import Project
from typing import Any, Optional, Literal
from pydantic import field_validator, ValidationError, model_validator
from citadel.fw.exc import FieldValidationError
from copy import deepcopy
from datetime import datetime, timezone
import base64
import logging
import os
import re
import asyncio
import tempfile
from kubernetes import client, config
from kubernetes.stream import stream as k8s_stream
from sqlalchemy.orm.attributes import flag_modified
import yaml
from citadel.celery_app import app as celery_app
from citadel.service.s3_storage import S3StorageService
from citadel.crypto import encrypt_password, decrypt_password
from citadel.fw.model import ts_now
from citadel.tasks.tracker import create_task_run, sync_task_run

from citadel.backup_service.pgsql.model import PgSqlBackupRepository
from .state import PgSqlState

logger = logging.getLogger(__name__)


from .model import PgSqlPlatform, PgSqlPlatformState


def build_promote_dr_state(
    *,
    source_id: int | None = None,
    source_name: str | None = None,
    target_name: str | None = None,
    source_cluster: dict[str, Any] | None = None,
    target_cluster: dict[str, Any] | None = None,
    replication_mode: str = "streaming",
    replica_source_port: int = 5432,
    run_id: int | None = None,
    initial_message: str = "Waiting to start",
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step DR failover/promotion workflow."""
    now = ts_now().isoformat()
    return {
        "run_id": run_id,
        "operation": "promote",
        "status": "in_progress",
        "started_at": now,
        "updated_at": now,
        "completed_at": None,
        "error": None,
        "context": {
            "source_id": source_id,
            "source_name": source_name,
            "target_name": target_name,
            "source_cluster": source_cluster,
            "target_cluster": target_cluster,
            "replication_mode": replication_mode,
            "replica_source_port": replica_source_port,
            "source_was_up": None,
        },
        "steps": [
            {
                "key": "fence_source_readonly",
                "label": "Fence source cluster to read-only (if online)",
                "status": "pending",
                "message": initial_message,
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "wait_zero_lag_and_stop_source",
                "label": "Wait for 0 replication lag & stop source cluster",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "promote_cluster",
                "label": "Update cluster spec & deploy standalone primary",
                "status": "pending",
                "message": "Waiting for previous step",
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
            {
                "key": "reconfigure_source_as_replica",
                "label": "Reconfigure source cluster as DR replica & start",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
        ],
    }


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
            "is_stopped",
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
                "description": "Link this cluster to a PostgreSQL Backup Repository for Barman ObjectStore WAL archiving and backups.",
                "order": 3,
                "fields": ["backup_repository_id"],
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
            "backup_repository_id": {
                "order": 16,
                "label": "Backup Repository",
                "fieldset": "backup",
                "column_span": 2,
            },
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
                    {"label": "Direct Streaming (pg_basebackup / Cilium)", "value": "streaming"},
                    {"label": "Object Store (S3 / Barman WAL)", "value": "object_store"},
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

    async def _validate_replica_backup_requirement(
        self,
        *,
        is_replica: bool,
        replica_source_id: int | None,
        replication_mode: str | None,
    ) -> None:
        """Reject object-store-based replication when the source primary has no backup configured."""
        if not is_replica or not replica_source_id:
            return
        if replication_mode not in ("object_store", "hybrid"):
            return
        source_model = await self.session.get(PgSqlPlatform, replica_source_id)
        if source_model is not None and not source_model.backup_repository_id:
            raise FieldValidationError(
                field_location=["replication_mode"],
                message=(
                    f"Source cluster '{source_model.name}' does not have a Backup Repository "
                    f"linked for {replication_mode} replication."
                ),
            )

    async def validate_data(
        self, data: Any, mode: Optional[VALIDATION_MODE] = None
    ) -> Any:
        """Validate PostgreSQL cluster configuration including DR replica backup requirements."""
        data = await super().validate_data(data, mode)
        await self._validate_replica_backup_requirement(
            is_replica=bool(getattr(data, "is_replica", False)),
            replica_source_id=getattr(data, "replica_source_id", None),
            replication_mode=getattr(data, "replication_mode", "streaming"),
        )
        return data

    async def update(self, model_id: int, data: Any) -> PgSqlPlatform:
        """Update a PostgreSQL cluster while enforcing DR replica backup requirements."""
        model = await self.get(model_id)
        update_data = data.model_dump(exclude_unset=True)
        await self._validate_replica_backup_requirement(
            is_replica=bool(update_data.get("is_replica", model.is_replica)),
            replica_source_id=update_data.get("replica_source_id", model.replica_source_id),
            replication_mode=update_data.get("replication_mode", model.replication_mode),
        )
        return await super().update(model_id, data)

    async def template_vars(self, model: PgSqlPlatform) -> dict:
        vars = model.model_dump()
        self.populate_scheduling_vars(
            model, vars, pod_labels={"cnpg.io/cluster": model.name}
        )

        # Resolve namespace
        vars["namespace"] = await self._resolve_namespace(model)

        is_fenced = False
        if model.id is not None:
            try:
                state = await self.platform_state(model)
                extra = getattr(state, "extra_data", None) if state else None
                if isinstance(extra, dict):
                    is_fenced = bool(extra.get("fenced_readonly"))
            except TypeError:
                pass
        vars["is_fenced"] = is_fenced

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


        vars["backup_destination"] = None
        vars["backup_retention_policy"] = "30d"
        vars["backup_encryption"] = ""
        if model.backup_repository_id:
            repo = await self.session.get(
                PgSqlBackupRepository, model.backup_repository_id
            )
            if repo:
                cluster_key = f"{model.name}-{model.uuid}"
                scoped_dest = f"{repo.backup_destination.rstrip('/')}/{cluster_key}"
                vars["backup_destination"] = scoped_dest
                vars["backup_retention_policy"] = repo.retention_policy
                vars["backup_encryption"] = repo.encryption
                stripped = scoped_dest.removeprefix("s3://")
                bucket, _, path = stripped.partition("/")
                vars["backup_bucket"] = bucket
                vars["backup_path"] = f"/{path}" if path else "/"
                if repo.s3_storage_id:
                    s3_svc = S3StorageService(self.request, self.session)
                    s3_storage = await s3_svc.get(repo.s3_storage_id)
                    vars["s3_region"] = s3_storage.region
                    vars["s3_access_key"] = s3_storage.access_key
                    vars["s3_endpoint_url"] = s3_storage.endpoint_url
                    if s3_storage.secret_key:
                        try:
                            vars["s3_secret_key"] = decrypt_password(
                                s3_storage.secret_key
                            )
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

        vars["is_cross_cluster"] = False
        vars["is_cross_cluster_cilium"] = False
        vars["replica_source_namespace"] = None

        if model.is_replica and model.replica_source_id:
            source_model = await self.get(model.replica_source_id)
            vars["replica_source_cluster"] = source_model.name
            source_ns = await self._resolve_namespace(source_model)
            vars["replica_source_namespace"] = source_ns
            is_cross_cluster = await self._is_cross_cluster_pair(source_model, model)
            is_cross_cluster_cilium = bool(
                is_cross_cluster
                and model.replication_mode in ("streaming", "hybrid")
                and not model.replica_source_host
            )
            if self._decommissioning and is_cross_cluster_cilium:
                if await self._has_sibling_cross_cluster_replica(model):
                    is_cross_cluster_cilium = False
            vars["is_cross_cluster"] = is_cross_cluster
            vars["is_cross_cluster_cilium"] = is_cross_cluster_cilium
            if model.replica_source_host:
                vars["replica_source_host"] = model.replica_source_host
            elif is_cross_cluster and model.replication_mode in ("streaming", "hybrid"):
                vars["replica_source_host"] = (
                    f"{source_model.name}-repl.{source_ns}.svc.cluster.local"
                )
            else:
                vars["replica_source_host"] = (
                    f"{source_model.name}-rw.{source_ns}.svc.cluster.local"
                )
            vars["replica_source_port"] = model.replica_source_port or 5432

            if model.replication_mode in ("object_store", "hybrid"):
                source_repo = (
                    await self.session.get(
                        PgSqlBackupRepository, source_model.backup_repository_id
                    )
                    if source_model.backup_repository_id
                    else None
                )
                if not source_repo or not source_repo.backup_destination:
                    raise ValueError(
                        f"Source primary '{source_model.name}' must have a Backup Repository linked for {model.replication_mode} replication."
                    )
                source_key = f"{source_model.name}-{source_model.uuid}"
                vars["replica_backup_destination"] = (
                    f"{source_repo.backup_destination.rstrip('/')}/{source_key}"
                )
                if source_repo.s3_storage_id:
                    s3_svc = S3StorageService(self.request, self.session)
                    rep_s3 = await s3_svc.get(source_repo.s3_storage_id)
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

            if model.replication_mode in ("streaming", "hybrid") and not self._decommissioning:
                tls_bundle = await self._fetch_primary_replication_tls(source_model)
                if not (
                    tls_bundle.get("ca.crt")
                    and tls_bundle.get("tls.crt")
                    and tls_bundle.get("tls.key")
                ):
                    raise RuntimeError(
                        f"Failed to fetch primary replication TLS secrets from '{source_model.name}' "
                        f"in namespace '{source_ns}'. Ensure the primary cluster is online and "
                        f"'{source_model.name}-replication' / '{source_model.name}-tls' secrets exist."
                    )
                vars["replica_tls_ca_crt"] = tls_bundle.get("ca.crt")
                vars["replica_tls_crt"] = tls_bundle.get("tls.crt")
                vars["replica_tls_key"] = tls_bundle.get("tls.key")

        return vars

    async def _is_cross_cluster_pair(
        self, source_model: PgSqlPlatform, target_model: PgSqlPlatform
    ) -> bool:
        """Return True if source and target PostgreSQL clusters live on different K8s clusters."""
        try:
            source_project = await self.project(source_model)
            target_project = await self.project(target_model)
        except Exception:
            return False
        src_cid = getattr(source_project, "k8s_cluster_id", None) if source_project else None
        tgt_cid = getattr(target_project, "k8s_cluster_id", None) if target_project else None
        return src_cid is not None and tgt_cid is not None and src_cid != tgt_cid

    async def _has_sibling_cross_cluster_replica(self, model: PgSqlPlatform) -> bool:
        """Return True if another active replica on the same K8s cluster shares the shadow Service."""
        if not model.replica_source_id:
            return False
        try:
            replica_project = await self.project(model)
            k8s_cluster_id = getattr(replica_project, "k8s_cluster_id", None)
            if k8s_cluster_id is None:
                return False
            stmt = (
                select(PgSqlPlatform)
                .join(Project, Project.id == PgSqlPlatform.project_id)
                .join(PgSqlPlatformState, PgSqlPlatformState.platform_id == PgSqlPlatform.id)
                .where(PgSqlPlatform.id != model.id)
                .where(PgSqlPlatform.is_replica == True)
                .where(PgSqlPlatform.replica_source_id == model.replica_source_id)
                .where(PgSqlPlatform.replication_mode.in_(["streaming", "hybrid"]))
                .where(Project.k8s_cluster_id == k8s_cluster_id)
                .where(PgSqlPlatformState.active == True)
            )
            res = await self.session.exec(stmt)
            siblings = [s for s in res.all() if not s.replica_source_host]
            return len(siblings) > 0
        except Exception:
            return False

    async def _ensure_namespace(
        self, kubeconfig: str | None, namespace: str
    ) -> None:
        """Ensure a Kubernetes namespace exists on the target cluster."""
        if not namespace or namespace == "default":
            return

        def _create_if_missing() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                core_v1.read_namespace(name=namespace)
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespace(
                        body=client.V1Namespace(
                            metadata=client.V1ObjectMeta(name=namespace)
                        )
                    )
                    logger.info(f"Created namespace {namespace} for cross-cluster Cilium shadow Service")
                else:
                    raise

        await asyncio.to_thread(_create_if_missing)

    async def _ensure_primary_cilium_global_service(
        self, source_model: PgSqlPlatform
    ) -> None:
        """Ensure the <primary>-repl Cilium global Service exists on the source cluster."""
        source_kc = await self.kubeconfig(source_model)
        source_ns = await self._resolve_namespace(source_model)
        source_proj = await self.project(source_model)
        svc_name = f"{source_model.name}-repl"
        svc_body = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": svc_name,
                "namespace": source_ns,
                "annotations": {
                    "service.cilium.io/global": "true",
                    "service.cilium.io/shared": "true",
                },
                "labels": {
                    "manager": "citadel",
                    "citadel.dataxera.com/service-role": "cilium-replication-primary",
                    **(
                        {"project": str(source_proj.title)}
                        if source_proj and getattr(source_proj, "title", None)
                        else {}
                    ),
                    **(
                        {"service": str(source_model.title)}
                        if getattr(source_model, "title", None)
                        else {}
                    ),
                },
            },
            "spec": {
                "type": "ClusterIP",
                "ports": [
                    {
                        "port": 5432,
                        "targetPort": 5432,
                        "protocol": "TCP",
                        "name": "postgres",
                    }
                ],
                "selector": {
                    "cnpg.io/cluster": source_model.name,
                    "cnpg.io/instanceRole": "primary",
                },
            },
        }

        def _apply() -> None:
            k8s_client = self._build_k8s_client(source_kc)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                core_v1.create_namespaced_service(namespace=source_ns, body=svc_body)
                logger.info(f"Created primary Cilium global Service {source_ns}/{svc_name}")
            except client.exceptions.ApiException as exc:
                if exc.status == 409:
                    core_v1.patch_namespaced_service(
                        name=svc_name, namespace=source_ns, body=svc_body
                    )
                else:
                    raise

        await asyncio.to_thread(_apply)

    async def _delete_cilium_repl_service(
        self, kubeconfig: str | None, namespace: str, service_name: str
    ) -> None:
        """Delete a stale Cilium replication Service if present (ignoring 404)."""
        def _delete() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                core_v1.delete_namespaced_service(name=service_name, namespace=namespace)
                logger.info(f"Deleted stale Cilium Service {namespace}/{service_name}")
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise

        await asyncio.to_thread(_delete)

    async def deploy(self, model: PgSqlPlatform):
        """Deploy PostgreSQL cluster, preparing cross-cluster Cilium global Services when needed."""
        if (
            model.is_replica
            and model.replica_source_id
            and model.replication_mode in ("streaming", "hybrid")
            and not model.replica_source_host
        ):
            source_model = await self.get(model.replica_source_id)
            if await self._is_cross_cluster_pair(source_model, model):
                await self._ensure_primary_cilium_global_service(source_model)
                source_ns = await self._resolve_namespace(source_model)
                replica_ns = await self._resolve_namespace(model)
                if source_ns != replica_ns:
                    replica_kc = await self.kubeconfig(model)
                    await self._ensure_namespace(replica_kc, source_ns)
        await super().deploy(model)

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

    async def _set_cluster_hibernation(
        self, model: PgSqlPlatform, *, stopped: bool
    ) -> dict[str, Any]:
        """Toggle CNPG hibernation and ArgoCD sync for a PostgreSQL cluster."""
        state = await self.platform_state(model)
        if not state or not state.active:
            raise ValueError(f"Cluster '{model.name}' must be active.")

        model.is_stopped = stopped
        await self.session.commit()
        await self.deploy(model)

        return {
            "status": "stopped" if stopped else "started",
            "cluster": model.name,
            "is_stopped": model.is_stopped,
        }

    async def stop_cluster(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Stop (hibernate) a PostgreSQL cluster without decommissioning it."""
        return await self._set_cluster_hibernation(model, stopped=True)

    async def start_cluster(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Start (unhibernate) a stopped PostgreSQL cluster."""
        return await self._set_cluster_hibernation(model, stopped=False)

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
        if not model.is_replica:
            service_names.append(f"{model.name}-repl")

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
        if not source_model.backup_repository_id:
            raise ValueError(
                "Source cluster does not have a backup repository configured."
            )
        source_repo = await self.session.get(
            PgSqlBackupRepository, source_model.backup_repository_id
        )
        if not source_repo or not source_repo.backup_destination:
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
            restore_backup_destination=source_repo.backup_destination,
            restore_s3_storage_id=source_repo.s3_storage_id,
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
        replication_mode: str = "streaming",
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
        if replication_mode in ("object_store", "hybrid") and not source_model.backup_repository_id:
            raise ValueError(
                f"Source cluster '{source_model.name}' does not have a Backup Repository linked for {replication_mode} replication."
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
        await self.session.commit()
        await self.deploy(model)
        return model

    async def _build_cluster_meta(
        self, cluster: PgSqlPlatform
    ) -> dict[str, Any]:
        """Build a snapshot of cluster, project, and Kubernetes cluster metadata."""
        project = (
            await self.session.get(Project, cluster.project_id)
            if cluster.project_id
            else None
        )
        k8s = (
            await self.session.get(K8sCluster, project.k8s_cluster_id)
            if project and project.k8s_cluster_id
            else None
        )
        return {
            "id": cluster.id,
            "name": cluster.name,
            "title": cluster.title,
            "project_id": project.id if project else cluster.project_id,
            "project_name": project.name if project else None,
            "project_title": project.title if project else None,
            "k8s_cluster_id": k8s.id if k8s else (project.k8s_cluster_id if project else None),
            "k8s_cluster_name": k8s.name if k8s else None,
            "k8s_cluster_title": k8s.title if k8s else None,
        }

    async def start_promote(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Enqueue a multi-step background DR failover/promotion workflow."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")
        state = await self.platform_state(model)
        if not state or not state.active:
            raise ValueError(f"Cluster '{model.name}' must be active before promoting.")

        existing = (state.extra_data or {}).get("dr_state") or {}
        if existing.get("status") == "in_progress":
            raise ValueError("A DR workflow is already in progress for this cluster.")

        triggered_by = None
        if hasattr(self.request, "state") and hasattr(self.request.state, "user"):
            user = self.request.state.user
            triggered_by = getattr(user, "email", None) or getattr(
                user, "username", None
            )

        source_name = None
        source_cluster_meta = None
        if model.replica_source_id:
            source_cluster = await self.session.get(
                PgSqlPlatform, model.replica_source_id
            )
            if source_cluster:
                source_name = source_cluster.name
                source_cluster_meta = await self._build_cluster_meta(source_cluster)
        target_cluster_meta = await self._build_cluster_meta(model)

        dr_state = build_promote_dr_state(
            source_id=model.replica_source_id,
            source_name=source_name,
            target_name=model.name,
            source_cluster=source_cluster_meta,
            target_cluster=target_cluster_meta,
            replication_mode=model.replication_mode,
            replica_source_port=model.replica_source_port,
            initial_message="Queued",
        )
        run = await create_task_run(
            self.session,
            task_type="pgsql_failover",
            resource_type="pgsql",
            resource_id=model.id,
            related_resource_type="pgsql" if model.replica_source_id else None,
            related_resource_id=model.replica_source_id,
            resource_name=model.name,
            operation="promote",
            steps=dr_state["steps"],
            context=dr_state["context"],
            triggered_by=triggered_by,
        )
        dr_state["run_id"] = run.id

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

        await sync_task_run(
            self.session,
            dr_state.get("run_id"),
            status="in_progress",
            steps=dr_state.get("steps"),
            context=dr_state.get("context"),
            error=None,
        )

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

    async def _run_metadata_sql(
        self, model: PgSqlPlatform, sql: str, database: str = "postgres"
    ) -> list[str]:
        """Run a read-only metadata query on the primary pod of a PostgreSQL cluster."""
        _, kubeconfig, namespace = await self._resolve_k8s_context(model)

        def _exec() -> list[str]:
            api_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(api_client)
            core_v1 = client.CoreV1Api(api_client)
            info = _inspect_cnpg_cluster(custom_api, namespace, model.name)
            pod_name = info.get("current_primary")
            if not pod_name:
                raise RuntimeError(f"No primary pod found for PostgreSQL cluster '{model.name}'.")
            out = _exec_pg_sql(core_v1, namespace, pod_name, sql, database=database)
            return [line.strip() for line in out.splitlines() if line.strip()]

        return await asyncio.to_thread(_exec)

    async def list_databases(self, model: PgSqlPlatform) -> list[str]:
        """List non-template databases on a PostgreSQL cluster."""
        return await self._run_metadata_sql(
            model,
            "SELECT datname FROM pg_database WHERE datistemplate = false AND datallowconn = true ORDER BY datname;",
        )

    async def list_schemas(self, model: PgSqlPlatform, database: str) -> list[str]:
        """List non-system schemas in a PostgreSQL database."""
        safe_db = _validate_pg_identifier(database, "database name")
        return await self._run_metadata_sql(
            model,
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name NOT IN ('pg_catalog', 'information_schema') "
            "AND schema_name NOT LIKE 'pg_toast%' AND schema_name NOT LIKE 'pg_temp%' "
            "ORDER BY schema_name;",
            database=safe_db,
        )

    async def list_tables(
        self, model: PgSqlPlatform, database: str, schema: str
    ) -> list[dict[str, str]]:
        """List tables and views in a PostgreSQL schema."""
        safe_db = _validate_pg_identifier(database, "database name")
        safe_schema = _validate_pg_identifier(schema, "schema name")
        lines = await self._run_metadata_sql(
            model,
            f"SELECT table_name, table_type FROM information_schema.tables "
            f"WHERE table_schema = '{safe_schema}' ORDER BY table_name;",
            database=safe_db,
        )
        items: list[dict[str, str]] = []
        for line in lines:
            parts = line.split("|", 1)
            if parts[0]:
                items.append(
                    {
                        "name": parts[0].strip(),
                        "table_type": parts[1].strip() if len(parts) > 1 else "BASE TABLE",
                    }
                )
        return items

    async def list_columns(
        self, model: PgSqlPlatform, database: str, schema: str, table: str
    ) -> list[dict[str, str]]:
        """List columns and data types for a PostgreSQL table."""
        safe_db = _validate_pg_identifier(database, "database name")
        safe_schema = _validate_pg_identifier(schema, "schema name")
        safe_tbl = _validate_pg_identifier(table, "table name")
        lines = await self._run_metadata_sql(
            model,
            f"SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = '{safe_schema}' AND table_name = '{safe_tbl}' "
            f"ORDER BY ordinal_position;",
            database=safe_db,
        )
        cols: list[dict[str, str]] = []
        for line in lines:
            parts = line.split("|", 1)
            if parts[0]:
                cols.append(
                    {
                        "name": parts[0].strip(),
                        "type": parts[1].strip() if len(parts) > 1 else "",
                    }
                )
        return cols

    async def list_partitions(
        self, model: PgSqlPlatform, database: str, schema: str, table: str
    ) -> list[str]:
        """List child partition table names for a partitioned PostgreSQL table."""
        safe_db = _validate_pg_identifier(database, "database name")
        safe_schema = _validate_pg_identifier(schema, "schema name")
        safe_tbl = _validate_pg_identifier(table, "table name")
        return await self._run_metadata_sql(
            model,
            f"SELECT c.relname FROM pg_inherits i "
            f"JOIN pg_class p ON p.oid = i.inhparent "
            f"JOIN pg_class c ON c.oid = i.inhrelid "
            f"JOIN pg_namespace pn ON pn.oid = p.relnamespace "
            f"WHERE pn.nspname = '{safe_schema}' AND p.relname = '{safe_tbl}' "
            f"ORDER BY c.relname;",
            database=safe_db,
        )

    async def get_replication_status(self, model: PgSqlPlatform) -> dict[str, Any]:
        """Inspect live CNPG CR and PostgreSQL WAL/LSN state for a DR replica cluster."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")

        replica_kubeconfig = await self.kubeconfig(model)
        replica_ns = await self._resolve_namespace(model)

        source_model: PgSqlPlatform | None = None
        source_kubeconfig: str | None = None
        source_ns: str | None = None
        if model.replica_source_id:
            try:
                source_model = await self.get(model.replica_source_id)
                source_kubeconfig = await self.kubeconfig(source_model)
                source_ns = await self._resolve_namespace(source_model)
            except Exception as exc:
                logger.debug(
                    f"Could not resolve source cluster {model.replica_source_id} for {model.name}: {exc}"
                )
                source_model = None

        is_cross_cluster = False
        resolved_source_host = model.replica_source_host
        if source_model and source_ns:
            is_cross_cluster = await self._is_cross_cluster_pair(source_model, model)
            if not resolved_source_host:
                if is_cross_cluster and model.replication_mode in ("streaming", "hybrid"):
                    resolved_source_host = f"{source_model.name}-repl.{source_ns}.svc.cluster.local"
                else:
                    resolved_source_host = f"{source_model.name}-rw.{source_ns}.svc.cluster.local"

        def _collect() -> dict[str, Any]:
            replica_client = self._build_k8s_client(replica_kubeconfig)
            replica_custom = client.CustomObjectsApi(replica_client)
            replica_core = client.CoreV1Api(replica_client)

            replica_info = _inspect_cnpg_cluster(
                replica_custom, replica_ns, model.name
            )
            wal_receiver: dict[str, Any] | None = None
            in_recovery: bool | None = None
            receive_lsn: str | None = None
            replay_lsn: str | None = None
            last_replay_at: str | None = None
            lag_seconds: float | None = None

            primary_pod = replica_info.get("current_primary")
            if primary_pod:
                rec_out = _exec_pg_sql(
                    replica_core,
                    replica_ns,
                    primary_pod,
                    (
                        "SELECT pg_is_in_recovery(), "
                        "COALESCE(pg_last_wal_receive_lsn()::text, ''), "
                        "COALESCE(pg_last_wal_replay_lsn()::text, ''), "
                        "COALESCE(pg_last_xact_replay_timestamp()::text, ''), "
                        "COALESCE(ROUND(EXTRACT(EPOCH FROM (now() - pg_last_xact_replay_timestamp()))::numeric, 2)::text, '');"
                    ),
                )
                if rec_out:
                    parts = rec_out.splitlines()[0].split("|")
                    if len(parts) >= 5:
                        in_recovery = parts[0].strip().lower() in ("t", "true", "1")
                        receive_lsn = parts[1].strip() or None
                        replay_lsn = parts[2].strip() or None
                        last_replay_at = parts[3].strip() or None
                        try:
                            lag_seconds = float(parts[4].strip()) if parts[4].strip() else None
                        except ValueError:
                            lag_seconds = None

                if replica_info.get("timeline_id") is None:
                    tl_out = _exec_pg_sql(
                        replica_core,
                        replica_ns,
                        primary_pod,
                        "SELECT timeline_id FROM pg_control_checkpoint();",
                    )
                    if tl_out and tl_out.splitlines()[0].strip().isdigit():
                        replica_info["timeline_id"] = int(tl_out.splitlines()[0].strip())

                wr_out = _exec_pg_sql(
                    replica_core,
                    replica_ns,
                    primary_pod,
                    (
                        "SELECT COALESCE(status, ''), COALESCE(sender_host, ''), "
                        "COALESCE(sender_port::text, ''), COALESCE(written_lsn::text, ''), "
                        "COALESCE(flushed_lsn::text, ''), COALESCE(latest_end_lsn::text, ''), "
                        "COALESCE(last_msg_receipt_time::text, ''), "
                        "COALESCE(received_tli::text, '') "
                        "FROM pg_stat_wal_receiver LIMIT 1;"
                    ),
                )
                if wr_out:
                    wr_parts = wr_out.splitlines()[0].split("|")
                    if len(wr_parts) >= 7:
                        received_tli = (
                            int(wr_parts[7].strip())
                            if len(wr_parts) >= 8 and wr_parts[7].strip().isdigit()
                            else None
                        )
                        wal_receiver = {
                            "status": wr_parts[0].strip() or None,
                            "sender_host": wr_parts[1].strip() or None,
                            "sender_port": int(wr_parts[2]) if wr_parts[2].strip().isdigit() else None,
                            "received_lsn": wr_parts[3].strip() or None,
                            "flushed_lsn": wr_parts[4].strip() or None,
                            "latest_end_lsn": wr_parts[5].strip() or None,
                            "last_msg_receipt_time": wr_parts[6].strip() or None,
                            "received_tli": received_tli,
                        }
                        if wal_receiver.get("status") == "streaming" and received_tli is not None:
                            replica_info["timeline_id"] = received_tli

            source_payload: dict[str, Any] = {
                "id": model.replica_source_id,
                "name": source_model.name if source_model else None,
                "title": (source_model.title or source_model.name) if source_model else None,
                "reachable": False,
                "phase": None,
                "current_primary": None,
                "timeline_id": None,
                "current_lsn": None,
                "last_archived_wal": None,
                "last_archived_time": None,
                "archiver_failed_count": None,
            }

            if source_model and source_ns:
                source_client = self._build_k8s_client(source_kubeconfig)
                source_custom = client.CustomObjectsApi(source_client)
                source_core = client.CoreV1Api(source_client)
                src_info = _inspect_cnpg_cluster(
                    source_custom, source_ns, source_model.name
                )
                source_payload["phase"] = src_info.get("phase")
                source_payload["current_primary"] = src_info.get("current_primary")
                source_payload["timeline_id"] = src_info.get("timeline_id")

                src_pod = src_info.get("current_primary")
                if src_pod:
                    src_out = _exec_pg_sql(
                        source_core,
                        source_ns,
                        src_pod,
                        (
                            "SELECT pg_current_wal_lsn()::text, "
                            "COALESCE(a.archived_count::text, '0'), "
                            "COALESCE(a.last_archived_wal, ''), "
                            "COALESCE(a.last_archived_time::text, ''), "
                            "COALESCE(a.failed_count::text, '0') "
                            "FROM pg_stat_archiver a;"
                        ),
                    )
                    if src_out:
                        s_parts = src_out.splitlines()[0].split("|")
                        if len(s_parts) >= 5:
                            source_payload["reachable"] = True
                            source_payload["current_lsn"] = s_parts[0].strip() or None
                            source_payload["last_archived_wal"] = s_parts[2].strip() or None
                            source_payload["last_archived_time"] = s_parts[3].strip() or None
                            try:
                                source_payload["archiver_failed_count"] = int(s_parts[4].strip())
                            except ValueError:
                                source_payload["archiver_failed_count"] = None

            src_lsn_int = _parse_pg_lsn(source_payload.get("current_lsn"))
            rep_lsn_int = _parse_pg_lsn(replay_lsn)
            lag_bytes: int | None = None
            if src_lsn_int is not None and rep_lsn_int is not None:
                lag_bytes = max(0, src_lsn_int - rep_lsn_int)

            sync_state, sync_message = _compute_sync_state(
                replication_mode=model.replication_mode,
                replica_phase=replica_info.get("phase"),
                in_recovery=in_recovery,
                replica_timeline=replica_info.get("timeline_id"),
                source_reachable=source_payload["reachable"],
                source_timeline=source_payload.get("timeline_id"),
                lag_bytes=lag_bytes,
                lag_seconds=lag_seconds,
                receive_lsn=receive_lsn,
                replay_lsn=replay_lsn,
                wal_receiver_status=(wal_receiver or {}).get("status"),
            )

            return {
                "is_replica": True,
                "replication_mode": model.replication_mode,
                "is_cross_cluster": is_cross_cluster,
                "replica_source_host": resolved_source_host,
                "sync_state": sync_state,
                "sync_message": sync_message,
                "lag_bytes": lag_bytes,
                "lag_seconds": lag_seconds,
                "checked_at": ts_now().isoformat(),
                "replica": {
                    "name": model.name,
                    "phase": replica_info.get("phase"),
                    "ready_instances": replica_info.get("ready_instances"),
                    "instances": replica_info.get("instances"),
                    "current_primary": primary_pod,
                    "timeline_id": replica_info.get("timeline_id"),
                    "in_recovery": in_recovery,
                    "receive_lsn": receive_lsn,
                    "replay_lsn": replay_lsn,
                    "last_replay_at": last_replay_at,
                },
                "source": source_payload,
                "wal_receiver": wal_receiver,
            }

        return await asyncio.to_thread(_collect)


def _parse_pg_lsn(lsn: str | None) -> int | None:
    """Parse a PostgreSQL WAL LSN string (X/Y) into a 64-bit byte offset."""
    if not lsn or not isinstance(lsn, str):
        return None
    cleaned = lsn.strip()
    if "/" not in cleaned:
        return None
    hi_str, lo_str = cleaned.split("/", 1)
    try:
        return (int(hi_str, 16) << 32) | int(lo_str, 16)
    except ValueError:
        return None


def _format_lag_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def _inspect_cnpg_cluster(
    custom_api: client.CustomObjectsApi, namespace: str, name: str
) -> dict[str, Any]:
    """Read summary status fields from a CNPG Cluster custom resource."""
    try:
        cluster = custom_api.get_namespaced_custom_object(
            group="postgresql.cnpg.io",
            version="v1",
            namespace=namespace,
            plural="clusters",
            name=name,
        )
    except Exception as exc:
        logger.debug(f"Could not inspect CNPG Cluster {namespace}/{name}: {exc}")
        return {}
    status = cluster.get("status") or {}
    return {
        "phase": status.get("phase"),
        "ready_instances": status.get("readyInstances"),
        "instances": status.get("instances"),
        "current_primary": status.get("currentPrimary"),
        "timeline_id": status.get("timelineID"),
    }


def _validate_pg_identifier(name: str, label: str = "identifier") -> str:
    """Validate a PostgreSQL identifier to prevent SQL injection."""
    clean = (name or "").strip()
    if not clean or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", clean):
        raise ValueError(f"Invalid {label}: {name!r}")
    return clean


def _exec_pg_sql(
    core_v1: client.CoreV1Api,
    namespace: str,
    pod_name: str,
    sql: str,
    database: str = "postgres",
) -> str:
    """Execute a read-only psql query inside a CNPG postgres container."""
    try:
        output = k8s_stream(
            core_v1.connect_get_namespaced_pod_exec,
            pod_name,
            namespace,
            container="postgres",
            command=["psql", "-U", "postgres", "-d", database, "-t", "-A", "-F", "|", "-c", sql],
            stderr=False,
            stdin=False,
            stdout=True,
            tty=False,
            _request_timeout=10,
        )
        return (output or "").strip()
    except Exception as exc:
        logger.debug(f"psql exec failed on {namespace}/{pod_name}: {exc}")
        return ""


def _compute_sync_state(
    *,
    replication_mode: str,
    replica_phase: str | None,
    in_recovery: bool | None,
    replica_timeline: int | None,
    source_reachable: bool,
    source_timeline: int | None,
    lag_bytes: int | None,
    lag_seconds: float | None,
    receive_lsn: str | None,
    replay_lsn: str | None,
    wal_receiver_status: str | None,
) -> tuple[str, str]:
    """Compute overall DR synchronization state and human-readable summary."""
    if replica_phase == "Degraded":
        return "disconnected", "Replica cluster is in Degraded state."

    if replica_phase != "Cluster in healthy state" or in_recovery is not True:
        return (
            "initializing",
            f"Replica cluster is initializing ({replica_phase or 'pending'}).",
        )

    if (
        source_reachable
        and source_timeline is not None
        and replica_timeline is not None
        and source_timeline != replica_timeline
    ):
        return (
            "disconnected",
            f"Timeline mismatch: replica is on timeline {replica_timeline}, source is on timeline {source_timeline}.",
        )

    if replication_mode == "streaming" and wal_receiver_status != "streaming":
        return (
            "disconnected",
            f"Streaming WAL receiver is not active (status: {wal_receiver_status or 'unavailable'}).",
        )

    if not source_reachable:
        return (
            "unknown",
            "Source primary is unreachable or unlinked; unable to compare current WAL LSN.",
        )

    if lag_bytes is not None and lag_bytes > 0:
        time_part = f" ({lag_seconds:.0f}s)" if lag_seconds is not None and lag_seconds > 0 else ""
        return (
            "catching_up",
            f"Replica is {_format_lag_bytes(lag_bytes)}{time_part} behind source primary.",
        )

    if receive_lsn and replay_lsn and receive_lsn != replay_lsn:
        return (
            "catching_up",
            "Replica has received newer WAL and is replaying changes.",
        )

    if replication_mode == "hybrid" and wal_receiver_status != "streaming":
        return (
            "synchronized",
            "Replica is synchronized via S3 WAL fallback (0 B lag; streaming receiver idle).",
        )

    return (
        "synchronized",
        "Replica is fully synchronized with source primary (0 B lag).",
    )



PgSqlPlatformService.with_state()(PgSqlState)

# Register the poller class
from .poller import PgSQLPoller
