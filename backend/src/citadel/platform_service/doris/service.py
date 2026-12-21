# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import os
import secrets
from typing import Any

from kubernetes import client

from citadel.crypto import decrypt_password
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from .model import DorisPlatform, DorisPlatformState

logger = logging.getLogger(__name__)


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
        """Return fields not exposed in standard resource representations."""
        return super().internal_fields() + ["admin_password", "operator_password"]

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

        vars["fe_jvm_xms_mb"] = int(round((vars.get("fe_jvm_xms_gb") or 3.0) * 1024))
        vars["fe_jvm_xmx_mb"] = int(round((vars.get("fe_jvm_xmx_gb") or 3.0) * 1024))
        vars["fe_service_name"] = self.fe_service_name(model)

        if model.admin_password:
            try:
                vars["admin_password"] = decrypt_password(model.admin_password)
            except Exception:
                vars["admin_password"] = model.admin_password

        vars["operator_username"] = "doris_operator"
        operator_pass = model.operator_password
        if operator_pass:
            try:
                operator_pass = decrypt_password(operator_pass)
            except Exception:
                operator_pass = model.operator_password
        else:
            operator_pass = secrets.token_urlsafe(16)
        vars["operator_password"] = operator_pass

        vars["fe_image"], vars["fe_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        vars["be_image"], vars["be_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "be-4.1.5", image_key="be"
        )

        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "doris", "main", "https://charts.selectdb.com", "doris", "25.8.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version

        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain

        component_labels = [
            ("fe", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "fe"}),
            ("be", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "be"}),
        ]
        self.populate_component_scheduling_vars(model, vars, component_labels)

        return vars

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
