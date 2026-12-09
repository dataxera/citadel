# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import asyncio
import os
import secrets
import logging
from typing import Any
from kubernetes import client
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.platform_service.base import PlatformService
from citadel.crypto import decrypt_password, encrypt_password
from .model import DorisPlatform, DorisPlatformState

logger = logging.getLogger(__name__)


class DorisPlatformService(PlatformService[DorisPlatform]):
    """Platform service for provisioning and managing Apache Doris clusters."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[DorisPlatformState] = DorisPlatformState

    @classmethod
    def model_class(cls) -> type[DorisPlatform]:
        """Returns the DorisPlatform model class."""
        return DorisPlatform

    @classmethod
    def service_path(cls) -> str:
        """Returns the base API path for this service."""
        return "/platform/doris"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Fields not exposed in standard resource representations."""
        return super().internal_fields() + ["admin_password", "operator_password"]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Fields that are redacted in API responses."""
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
                "description": "Frontend (FE) replicas, CPU/memory, JVM heap, and metadata storage.",
                "order": 1,
                "fields": [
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
                "description": "Backend (BE) replicas, CPU/memory, engine memory tunables, and data storage.",
                "order": 2,
                "fields": [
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
                "id": "placement",
                "label": "Kubernetes Placement",
                "description": "Cluster role and deployment method.",
                "order": 3,
                "fields": ["cluster_role", "deployment_method"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Returns the DynamicForm widgets configuration for UI fields."""
        return {
            **super().widgets(),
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
        """Resolves template variables required to render Doris manifests."""
        vars = model.model_dump()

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

        # Resolve FE image & tag
        vars["fe_image"], vars["fe_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        # Resolve BE image & tag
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
                stateful_sets = apps_api.list_namespaced_stateful_set(
                    namespace=namespace
                )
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
        """Return Doris operator selectors for Doris overview."""
        service_names = [
            f"{model.name}-fe-service",
            f"{model.name}-be-service",
            f"{model.name}-fe-internal",
            f"{model.name}-be-internal",
        ]
        if getattr(model, "enable_loadbalancer", False):
            service_names.append(f"{model.name}-mysql-lb")

        return ServiceOverviewSpec(
            pod_label_selectors=[f"app.doris.cluster={model.name}"],
            service_label_selectors=[f"app.doris.ownerreference/name={model.name}"],
            service_names=service_names,
            pvc_label_selectors=[
                f"app.doris.cluster={model.name}",
                f"app.doris.ownerreference/name={model.name}-be",
                f"app.doris.ownerreference/name={model.name}-fe",
            ],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
