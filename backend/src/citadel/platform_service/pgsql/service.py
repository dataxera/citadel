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
from datetime import datetime, timezone
import base64
import logging
import os
import asyncio
import tempfile
from kubernetes import client, config
import yaml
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
        }

    async def template_vars(self, model: PgSqlPlatform) -> dict:
        vars = model.model_dump()
        self.populate_scheduling_vars(
            model, vars, pod_labels={"cnpg.io/cluster": model.name}
        )

        # Resolve namespace
        vars["namespace"] = await self._resolve_namespace(model)

        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "pgsql", "main", "https://cloudnative-pg.github.io/charts", "cluster", "0.5.0"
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
        return vars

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
        service_names = [
            f"{model.name}-rw",
            f"{model.name}-ro",
            f"{model.name}-r",
            f"{model.name}-pooler-rw",
        ]
        if model.enable_loadbalancer:
            service_names.append(f"{model.name}-pgbouncer-lb")

        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"cnpg.io/cluster={model.name}",
                f"cnpg.io/poolerName={model.name}-pooler-rw",
            ],
            service_names=service_names,
            pvc_label_selectors=[f"cnpg.io/cluster={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name, f"{model.name}-pooler-rw"],
        )



PgSqlPlatformService.with_state()(PgSqlState)
router = PgSqlPlatformService.router()

# Register the poller class
from .poller import PgSQLPoller
