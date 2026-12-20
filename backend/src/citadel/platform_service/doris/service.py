# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import asyncio
import os
import secrets
import logging
from types import SimpleNamespace
from typing import Any
from kubernetes import client
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.platform_service.base import PlatformService
from citadel.platform_service.foundationdb.service import FoundationDBPlatformService
from citadel.fw.exc import FieldValidationError
from citadel.fw.service import before_create, before_update
from citadel.service.s3_storage.service import S3StorageService
from citadel.service.system_update.semver import parse_semver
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
    def fe_service_name(cls, model: DorisPlatform) -> str:
        """Return the Kubernetes Service name for Doris FE based on deployment mode."""
        if model.deployment_mode == "decoupled":
            return f"{model.name}-fe"
        return f"{model.name}-fe-service"

    @classmethod
    def ms_service_name(cls, model: DorisPlatform) -> str:
        """Return the Kubernetes Service name for Doris MetaService (decoupled mode)."""
        return f"{model.name}-ms"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Fields not exposed in standard resource representations."""
        return super().internal_fields() + [
            "admin_password",
            "operator_password",
        ]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Fields that are redacted in API responses."""
        return ["admin_password", "operator_password"]

    @classmethod
    def immutable_fields(cls) -> list[str]:
        """Fields that cannot be modified after cluster creation."""
        return super().immutable_fields() + ["deployment_mode", "compute_group_name"]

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
                "description": "Cluster identity, deployment mode, and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title", "deployment_mode"],
            },
            {
                "id": "decoupled_config",
                "label": "Decoupled Mode Configuration",
                "description": "FoundationDB, object storage vault (S3), and compute group settings for decoupled mode (Stack 0.2.0+).",
                "order": 1,
                "fields": [
                    "platform_fdb_id",
                    "s3_location",
                    "s3_storage_id",
                    "storage_vault_name",
                    "compute_group_name",
                ],
            },
            {
                "id": "fe_resources",
                "label": "FE Resources & Scaling",
                "description": "Frontend (FE) replicas, CPU/memory, JVM heap, metadata storage, and Kubernetes placement.",
                "order": 2,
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
                "label": "BE / Compute Group Resources",
                "description": "Backend / Compute Group replicas, CPU/memory, engine tunables, storage, and Kubernetes placement.",
                "order": 3,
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
                "id": "ms_resources",
                "label": "MetaService (MS) Resources",
                "description": "MetaService replicas, CPU/memory resources, and Kubernetes placement for decoupled mode.",
                "order": 4,
                "fields": [
                    "ms_cluster_role",
                    "ms_deployment_method",
                    "ms_replicas",
                    "ms_cpu_request",
                    "ms_cpu_limit",
                    "ms_mem_request",
                    "ms_mem_limit",
                ],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Returns the DynamicForm widgets configuration for UI fields."""
        decoupled_cond = {"field": "deployment_mode", "equals": "decoupled"}
        return {
            **super().widgets(),
            **cls.placement_widgets("fe", "FE", 7.8),
            **cls.placement_widgets("be", "BE / Compute Group", 8.8),
            **cls.placement_widgets("ms", "MetaService (MS)", 29.8, visible_when=decoupled_cond),
            "platform_fdb_id": {
                "order": 3.5,
                "label": "FoundationDB Cluster",
                "column_span": 2,
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "deployment_mode": {
                "order": 3,
                "type": "select",
                "options": [
                    {"value": "coupled", "label": "Coupled (Integrated FE + BE)"},
                    {"value": "decoupled", "label": "Decoupled (Compute-Storage Separation)"},
                ],
                "label": "Deployment Mode",
                "column_span": 2,
                "min_stack_version": "0.2.0",
                "max_stack_version": None,
            },
            "s3_location": {
                "order": 4,
                "label": "S3 Storage Location",
                "type": "s3-location",
                "scheme": "s3",
                "path_label": "Root Prefix",
                "path_placeholder": "e.g. doris",
                "column_span": 2,
                "storage_field": "s3_storage_id",
                "merged_fields": ["s3_storage_id"],
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "s3_storage_id": {
                "order": 5,
                "label": "S3 Storage",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "storage_vault_name": {
                "order": 7,
                "label": "Storage Vault Name",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "compute_group_name": {
                "order": 7.5,
                "label": "Compute Group Name",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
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
            "ms_replicas": {
                "order": 30,
                "type": "range",
                "min": 1,
                "max": 5,
                "step": 1,
                "label": "MetaService Replicas",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "ms_cpu_request": {
                "order": 31,
                "type": "range",
                "min": 0.1,
                "max": 8,
                "step": 0.1,
                "label": "MetaService CPU Request",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "ms_cpu_limit": {
                "order": 32,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "MetaService CPU Limit",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "ms_mem_request": {
                "order": 33,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "MetaService Memory Request (Gi)",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
            "ms_mem_limit": {
                "order": 34,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "MetaService Memory Limit (Gi)",
                "visible_when": {"field": "deployment_mode", "equals": "decoupled"},
            },
        }

    async def template_vars(self, model: DorisPlatform) -> dict:
        """Resolves template variables required to render Doris manifests."""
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

        # Resolve FE image & tag
        vars["fe_image"], vars["fe_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        # Resolve BE image & tag
        vars["be_image"], vars["be_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "be-4.1.5", image_key="be"
        )
        # Resolve MS image & tag (used in decoupled mode)
        vars["ms_image"], vars["ms_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "ms-4.1.5", image_key="ms"
        )

        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "doris", "main", "https://charts.selectdb.com", "doris", "25.8.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version

        disagg_repo, disagg_chart, disagg_version = await self.resolve_chart(
            model,
            "doris",
            "disaggregated",
            "https://charts.selectdb.com",
            "doris-disaggregated",
            "25.8.0",
        )
        vars["disaggregated_chart_repo"] = disagg_repo
        vars["disaggregated_chart_name"] = disagg_chart
        vars["disaggregated_chart_version"] = disagg_version

        if model.deployment_mode == "decoupled" and model.platform_fdb_id:
            fdb_svc = await FoundationDBPlatformService.get_service(self.request, self.session)
            fdb_model = await fdb_svc.get(model.platform_fdb_id)
            vars["fdb_cluster_name"] = fdb_model.name
            vars["fdb_namespace"] = await fdb_svc._resolve_namespace(fdb_model)

        if model.deployment_mode == "decoupled" and model.s3_storage_id:
            s3_svc = await S3StorageService.get_service(self.request, self.session)
            s3_storage = await s3_svc.get(model.s3_storage_id)
            vars["s3_region"] = s3_storage.region
            vars["s3_access_key"] = s3_storage.access_key
            vars["s3_endpoint"] = s3_storage.endpoint_url or f"https://s3.{s3_storage.region}.amazonaws.com"
            vars["s3_verify_ssl"] = s3_storage.verify_ssl
            s3_secret = s3_storage.secret_key or ""
            if s3_secret:
                try:
                    s3_secret = decrypt_password(s3_secret)
                except Exception:
                    s3_secret = s3_storage.secret_key
            vars["s3_secret_key"] = s3_secret

            loc = (model.s3_location or "").strip()
            if loc.startswith("s3://"):
                remainder = loc[5:]
                parts = remainder.split("/", 1)
                vars["s3_bucket"] = parts[0]
                vars["s3_prefix"] = parts[1].strip("/") if len(parts) > 1 and parts[1].strip("/") else "doris"
            else:
                vars["s3_bucket"] = ""
                vars["s3_prefix"] = "doris"

        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain

        # Per-component scheduling / affinity
        if model.deployment_mode == "decoupled":
            component_labels = [
                ("fe", {"app.doris.disaggregated.cluster": model.name, "app.doris.disaggregated.type": "fe"}),
                (
                    "be",
                    {
                        "app.doris.disaggregated.cluster": model.name,
                        "app.doris.disaggregated.type": "compute",
                        "app.doris.disaggregated.cg-uniqueid": model.compute_group_name,
                    },
                ),
                ("ms", {"app.doris.disaggregated.cluster": model.name, "app.doris.disaggregated.type": "ms"}),
            ]
        else:
            component_labels = [
                ("fe", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "fe"}),
                ("be", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "be"}),
                ("ms", {"app.doris.cluster": model.name, "app.kubernetes.io/component": "ms"}),
            ]
        self.populate_component_scheduling_vars(model, vars, component_labels)

        return vars

    async def _validate_decoupled_stack_version(self, model: DorisPlatform) -> None:
        """Ensure decoupled compute-storage mode is only used on Citadel stack >= 0.2.0."""
        if model.deployment_mode != "decoupled":
            return
        stack = await self._resolve_cluster_stack(model)
        if not stack or not getattr(stack, "version", None):
            return
        try:
            sv = parse_semver(stack.version)
        except (ValueError, AttributeError):
            return
        if (sv.major, sv.minor) < (0, 2):
            raise FieldValidationError(
                field_location=["deployment_mode"],
                message=(
                    f"Decoupled compute-storage mode requires Citadel stack 0.2.0 or higher "
                    f"(current cluster stack: {stack.version})."
                ),
            )

    @before_create
    async def _validate_on_create(self, model: DorisPlatform) -> None:
        """Validate stack compatibility before creating a Doris cluster."""
        await self._validate_decoupled_stack_version(model)

    @before_update
    async def _validate_on_update(self, model: DorisPlatform, data: DorisPlatform) -> None:
        """Validate stack compatibility before updating a Doris cluster."""
        await self._validate_decoupled_stack_version(data)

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
        if model.deployment_mode == "decoupled":
            service_names = [
                f"{model.name}-fe",
                f"{model.name}-fe-internal",
                f"{model.name}-ms",
                f"{model.name}-{model.compute_group_name}",
                f"{model.name}-{model.compute_group_name}-external",
                f"{model.name}-mysql-lb",
            ]
            pod_selectors = [
                f"app.doris.disaggregated.cluster={model.name}",
                f"job-name={model.name}-auth-init",
            ]
            svc_selectors = [f"app.doris.disaggregated.cluster={model.name}"]
            pvc_selectors = [f"app.doris.disaggregated.cluster={model.name}"]
        else:
            service_names = [
                f"{model.name}-fe-service",
                f"{model.name}-fe-internal",
                f"{model.name}-be-service",
                f"{model.name}-be-internal",
                f"{model.name}-mysql-lb",
            ]
            pod_selectors = [
                f"app.doris.cluster={model.name}",
                f"job-name={model.name}-auth-init",
            ]
            svc_selectors = [f"app.doris.ownerreference/name={model.name}"]
            pvc_selectors = [
                f"app.doris.cluster={model.name}",
                f"app.doris.ownerreference/name={model.name}-be",
                f"app.doris.ownerreference/name={model.name}-fe",
            ]

        return ServiceOverviewSpec(
            pod_label_selectors=pod_selectors,
            service_label_selectors=svc_selectors,
            service_names=service_names,
            pvc_label_selectors=pvc_selectors,
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
