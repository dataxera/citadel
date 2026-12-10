# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import os
from types import SimpleNamespace
from typing import Any
from kubernetes import client
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from .model import FoundationDBPlatform, FoundationDBPlatformState

logger = logging.getLogger(__name__)


class FoundationDBPlatformService(PlatformService[FoundationDBPlatform]):
    """Platform service for provisioning and managing FoundationDB clusters."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[FoundationDBPlatformState] = FoundationDBPlatformState

    @classmethod
    def model_class(cls) -> type[FoundationDBPlatform]:
        """Returns the FoundationDBPlatform model class."""
        return FoundationDBPlatform

    @classmethod
    def service_path(cls) -> str:
        """Returns the base API path for this service."""
        return "/platform/foundationdb"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Fields not exposed in standard resource representations."""
        return super().internal_fields() + ["cluster_role", "deployment_method"]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["log_storage_size", "storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for FoundationDB configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity, redundancy mode, and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title", "redundancy_mode"],
            },
            {
                "id": "controller_resources",
                "label": "Cluster Controller",
                "description": "Monitors cluster health, coordinates failure recovery, and recruits transaction/storage workers.",
                "order": 1,
                "fields": [
                    "cluster_controller_count",
                    "controller_cpu_request",
                    "controller_cpu_limit",
                    "controller_mem_request",
                    "controller_mem_limit",
                    "controller_cluster_role",
                    "controller_deployment_method",
                ],
            },
            {
                "id": "log_resources",
                "label": "Log Processes",
                "description": "Write-ahead transaction log servers (tlog) that durably persist committed mutations and serve as FDB coordinators.",
                "order": 2,
                "fields": [
                    "log_count",
                    "log_cpu_request",
                    "log_cpu_limit",
                    "log_mem_request",
                    "log_mem_limit",
                    "log_storage_size",
                    "log_cluster_role",
                    "log_deployment_method",
                ],
            },
            {
                "id": "storage_resources",
                "label": "Storage Processes",
                "description": "Stateful key-value storage servers that hold database shards on persistent volumes and serve read queries.",
                "order": 3,
                "fields": [
                    "storage_count",
                    "storage_cpu_request",
                    "storage_cpu_limit",
                    "storage_mem_request",
                    "storage_mem_limit",
                    "storage_size",
                    "storage_cluster_role",
                    "storage_deployment_method",
                ],
            },
            {
                "id": "stateless_resources",
                "label": "Stateless Processes",
                "description": "Stateless workers running commit proxies, GRV proxies, resolvers, ratekeeper, and data distributor roles.",
                "order": 4,
                "fields": [
                    "stateless_count",
                    "stateless_cpu_request",
                    "stateless_cpu_limit",
                    "stateless_mem_request",
                    "stateless_mem_limit",
                    "stateless_cluster_role",
                    "stateless_deployment_method",
                ],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Returns the DynamicForm widgets configuration for UI fields."""
        def _resource_widgets(prefix: str, label: str, order_base: int) -> dict[str, Any]:
            return {
                f"{prefix}_cpu_request": {
                    "order": order_base,
                    "type": "range",
                    "min": 0.1,
                    "max": 16,
                    "step": 0.1,
                    "label": f"{label} CPU Request",
                },
                f"{prefix}_cpu_limit": {
                    "order": order_base + 1,
                    "type": "range",
                    "min": 0.1,
                    "max": 16,
                    "step": 0.1,
                    "label": f"{label} CPU Limit",
                },
                f"{prefix}_mem_request": {
                    "order": order_base + 2,
                    "type": "range",
                    "min": 0.5,
                    "max": 64,
                    "step": 0.5,
                    "label": f"{label} Memory Request (Gi)",
                },
                f"{prefix}_mem_limit": {
                    "order": order_base + 3,
                    "type": "range",
                    "min": 0.5,
                    "max": 64,
                    "step": 0.5,
                    "label": f"{label} Memory Limit (Gi)",
                },
            }

        base_widgets = super().widgets()
        role_template = base_widgets.get("cluster_role", {})
        method_template = base_widgets.get("deployment_method", {})

        def _placement_widgets(prefix: str, label: str, order_base: float) -> dict[str, Any]:
            return {
                f"{prefix}_cluster_role": {
                    **role_template,
                    "order": order_base,
                    "label": f"{label} Cluster Role",
                },
                f"{prefix}_deployment_method": {
                    **method_template,
                    "order": order_base + 0.1,
                    "label": f"{label} Deployment Method",
                },
            }

        return {
            **base_widgets,
            **_placement_widgets("controller", "Controller", 50),
            **_placement_widgets("log", "Log", 51),
            **_placement_widgets("storage", "Storage", 52),
            **_placement_widgets("stateless", "Stateless", 53),
            "name": {
                "order": 1,
                "name_prefix": "fdb",
            },
            "redundancy_mode": {
                "order": 8,
                "type": "select",
                "options": [
                    {"value": "double", "label": "Double (2x — requires 3+ log & 2+ storage processes)"},
                ],
                "label": "Redundancy Mode",
                "column_span": 2,
            },
            "cluster_controller_count": {
                "order": 10,
                "type": "range",
                "min": 1,
                "max": 5,
                "step": 1,
                "label": "Cluster Controller Replicas",
            },
            **_resource_widgets("controller", "Controller", 11),
            "log_count": {
                "order": 20,
                "type": "range",
                "min": 3,
                "max": 9,
                "step": 1,
                "label": "Log Replicas",
            },
            **_resource_widgets("log", "Log", 21),
            "log_storage_size": {
                "order": 25,
                "label": "Log Storage Size",
            },
            "storage_count": {
                "order": 30,
                "type": "range",
                "min": 2,
                "max": 16,
                "step": 1,
                "label": "Storage Replicas",
            },
            **_resource_widgets("storage", "Storage", 31),
            "storage_size": {
                "order": 35,
                "label": "Storage Size per Storage Pod",
            },
            "stateless_count": {
                "order": 40,
                "type": "number",
                "min": -1,
                "max": 32,
                "step": 1,
                "label": "Stateless Replicas (-1 = auto)",
            },
            **_resource_widgets("stateless", "Stateless", 41),
        }

    async def template_vars(self, model: FoundationDBPlatform) -> dict:
        """Resolves template variables required to render FoundationDB manifests."""
        vars = model.model_dump()
        vars["image"], vars["image_tag"] = await self.resolve_image(
            model, "foundationdb", "foundationdb/foundationdb", "7.1.38"
        )
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model,
            "foundationdb",
            "main",
            "https://charts.selectdb.com",
            "doris-foundationdb",
            "25.8.0",
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version
        vars["namespace"] = await self._resolve_namespace(model)
        vars["cpu_request"] = max(
            model.controller_cpu_request,
            model.log_cpu_request,
            model.storage_cpu_request,
            model.stateless_cpu_request,
        )
        vars["cpu_limit"] = max(
            model.controller_cpu_limit,
            model.log_cpu_limit,
            model.storage_cpu_limit,
            model.stateless_cpu_limit,
        )
        vars["mem_request"] = max(
            model.controller_mem_request,
            model.log_mem_request,
            model.storage_mem_request,
            model.stateless_mem_request,
        )
        vars["mem_limit"] = max(
            model.controller_mem_limit,
            model.log_mem_limit,
            model.storage_mem_limit,
            model.stateless_mem_limit,
        )
        for comp, pclass in (
            ("controller", "cluster_controller"),
            ("log", "log"),
            ("storage", "storage"),
            ("stateless", "stateless"),
        ):
            comp_role = getattr(model, f"{comp}_cluster_role", None) or getattr(model, "cluster_role", None)
            comp_method = getattr(model, f"{comp}_deployment_method", None) or getattr(model, "deployment_method", None)
            comp_proxy = SimpleNamespace(cluster_role=comp_role, deployment_method=comp_method)
            sched = self.build_scheduling_config(
                comp_proxy,
                pod_labels={
                    "foundationdb.org/fdb-cluster-name": model.name,
                    "foundationdb.org/fdb-process-class": pclass,
                },
            )
            vars[f"{comp}_affinity_yaml"] = sched["affinity_yaml"]
        return vars

    async def restart_service(self, model: FoundationDBPlatform) -> dict:
        """Trigger a rolling restart of the FoundationDB operator Deployment."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            apps_api = client.AppsV1Api(k8s_client)
            restarted: list[str] = []
            try:
                deployments = apps_api.list_namespaced_deployment(namespace=namespace)
                for dep in deployments.items:
                    if dep.metadata and dep.metadata.name and dep.metadata.name.startswith(f"{model.name}-"):
                        self._patch_workload_restarted_at(
                            apps_api, namespace, "Deployment", dep.metadata.name, restarted_at
                        )
                        restarted.append(f"Deployment/{dep.metadata.name}")
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart FoundationDB {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")
            if not restarted:
                raise RuntimeError(
                    f"No restartable workloads found for {model.name} in namespace {namespace}"
                )
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)

    async def overview_spec(self, model: FoundationDBPlatform) -> ServiceOverviewSpec:
        """Return selectors for FoundationDB service overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"foundationdb.org/fdb-cluster-name={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            service_label_selectors=[
                f"foundationdb.org/fdb-cluster-name={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            pvc_label_selectors=[f"foundationdb.org/fdb-cluster-name={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
