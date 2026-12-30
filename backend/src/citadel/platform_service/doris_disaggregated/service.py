# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
import os
import secrets
from types import SimpleNamespace
from typing import Any

from kubernetes import client
from sqlmodel import select

from citadel.crypto import decrypt_password, encrypt_password
from citadel.fw.exc import FieldValidationError
from citadel.fw.service import before_create, before_update
from citadel.platform_service.base import PlatformService
from citadel.platform_service.foundationdb.service import FoundationDBPlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.service.s3_storage.service import S3StorageService
from citadel.service.system_update.semver import parse_semver
from .model import DorisDisaggregatedPlatform, DorisDisaggregatedPlatformState

logger = logging.getLogger(__name__)


class DorisDisaggregatedPlatformService(PlatformService[DorisDisaggregatedPlatform]):
    """Platform service for Apache Doris (Disaggregated) compute-storage decoupled clusters."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[DorisDisaggregatedPlatformState] = DorisDisaggregatedPlatformState

    @classmethod
    def model_class(cls) -> type[DorisDisaggregatedPlatform]:
        """Return the DorisDisaggregatedPlatform model class."""
        return DorisDisaggregatedPlatform

    @classmethod
    def service_path(cls) -> str:
        """Return the base API path for this service."""
        return "/platform/doris-disaggregated"

    @classmethod
    def fe_service_name(cls, model: DorisDisaggregatedPlatform) -> str:
        """Return the Kubernetes Service name for disaggregated Doris FE."""
        return f"{model.name}-fe"

    @classmethod
    def ms_service_name(cls, model: DorisDisaggregatedPlatform) -> str:
        """Return the Kubernetes Service name for disaggregated Doris MetaService."""
        return f"{model.name}-ms"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Return fields not exposed in standard create/edit schemas."""
        return super().internal_fields() + [
            "admin_password",
            "operator_password",
            "cloud_instance_id",
        ]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Return fields redacted in API responses."""
        return ["admin_password", "operator_password"]

    @classmethod
    def immutable_fields(cls) -> list[str]:
        """Return fields that cannot be modified after creation."""
        return super().immutable_fields() + ["compute_group_name"]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["fe_storage_size", "be_storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Doris (Disaggregated) configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title"],
            },
            {
                "id": "storage",
                "label": "Storage & Metadata",
                "description": "FoundationDB metadata store, S3 object storage vault, and compute group settings (Stack 0.2.0+).",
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
                "label": "Compute Group (BE) Resources",
                "description": "Compute Group replicas, CPU/memory, engine tunables, file cache storage, and Kubernetes placement.",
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
                "description": "MetaService replicas, CPU/memory resources, and Kubernetes placement.",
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
        """Return the DynamicForm widgets configuration for UI fields."""
        return {
            **super().widgets(),
            **cls.placement_widgets("fe", "FE", 7.8),
            **cls.placement_widgets("be", "Compute Group (BE)", 8.8),
            **cls.placement_widgets("ms", "MetaService (MS)", 29.8),
            "platform_fdb_id": {
                "order": 3,
                "label": "FoundationDB Cluster",
                "column_span": 2,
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
            },
            "s3_storage_id": {
                "order": 5,
                "label": "S3 Storage",
            },
            "storage_vault_name": {
                "order": 7,
                "label": "Storage Vault Name",
            },
            "compute_group_name": {
                "order": 7.5,
                "label": "Compute Group Name",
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
                "label": "Compute Group Replicas",
            },
            "fe_storage_size": {
                "order": 20,
                "label": "FE Storage Size (Meta)",
            },
            "be_storage_size": {
                "order": 21,
                "label": "Compute Group Storage Size (Cache)",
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
                "label": "Compute Group CPU Request",
            },
            "be_cpu_limit": {
                "order": 15,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "Compute Group CPU Limit",
            },
            "be_mem_request": {
                "order": 16,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Compute Group Memory Request (Gi)",
            },
            "be_mem_limit": {
                "order": 17,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Compute Group Memory Limit (Gi)",
            },
            "be_mem_limit_pct": {
                "order": 17.1,
                "type": "range",
                "min": 50,
                "max": 90,
                "step": 5,
                "label": "Compute Group Engine Memory Limit (%)",
            },
            "be_max_compaction_threads": {
                "order": 17.2,
                "type": "range",
                "min": 1,
                "max": 16,
                "step": 1,
                "label": "Compute Group Max Compaction Threads",
            },
            "ms_replicas": {
                "order": 30,
                "type": "range",
                "min": 1,
                "max": 5,
                "step": 1,
                "label": "MetaService Replicas",
            },
            "ms_cpu_request": {
                "order": 31,
                "type": "range",
                "min": 0.1,
                "max": 8,
                "step": 0.1,
                "label": "MetaService CPU Request",
            },
            "ms_cpu_limit": {
                "order": 32,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "MetaService CPU Limit",
            },
            "ms_mem_request": {
                "order": 33,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "MetaService Memory Request (Gi)",
            },
            "ms_mem_limit": {
                "order": 34,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "MetaService Memory Limit (Gi)",
            },
        }

    async def template_vars(self, model: DorisDisaggregatedPlatform) -> dict:
        """Resolve template variables required to render Doris (Disaggregated) manifests."""
        vars = model.model_dump()

        # Backfill nullable ORM fields for legacy DB rows
        vars.update(DorisDisaggregatedPlatform._compute_memory_defaults(vars))
        if vars.get("fe_jvm_extra_opts") is None:
            vars["fe_jvm_extra_opts"] = "-XX:+UseG1GC"
        if vars.get("be_mem_limit_pct") is None:
            vars["be_mem_limit_pct"] = 80
        if vars.get("be_max_compaction_threads") is None:
            vars["be_max_compaction_threads"] = 4

        vars["pin_cloud_unique_id"] = bool(model.cloud_instance_id)
        vars["fe_jvm_xms_mb"] = int(round((vars.get("fe_jvm_xms_gb") or 3.0) * 1024))
        vars["fe_jvm_xmx_mb"] = int(round((vars.get("fe_jvm_xmx_gb") or 3.0) * 1024))
        vars["fe_service_name"] = self.fe_service_name(model)

        if model.admin_password:
            try:
                vars["admin_password"] = decrypt_password(model.admin_password)
            except Exception:
                vars["admin_password"] = model.admin_password

        vars["operator_username"] = "doris_operator"
        operator_pass = model.operator_password or ""
        if operator_pass:
            try:
                operator_pass = decrypt_password(operator_pass)
            except Exception:
                operator_pass = model.operator_password
        vars["operator_password"] = operator_pass

        # Share images & disaggregated chart from the "doris" stack component.
        vars["fe_image"], vars["fe_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "fe-4.1.5", image_key="fe"
        )
        vars["be_image"], vars["be_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "be-4.1.5", image_key="be"
        )
        vars["ms_image"], vars["ms_image_tag"] = await self.resolve_image(
            model, "doris", "apache/doris", "ms-4.1.5", image_key="ms"
        )

        disagg_repo, disagg_chart, disagg_version = await self.resolve_chart(
            model,
            "doris",
            "disaggregated",
            "ghcr.io/dataxera/citadel/charts",
            "doris-disaggregated",
            "0.1.0",
        )
        vars["disaggregated_chart_repo"] = disagg_repo
        vars["disaggregated_chart_name"] = disagg_chart
        vars["disaggregated_chart_version"] = disagg_version
        vars["is_citadel_disaggregated_chart"] = (
            disagg_repo != "https://charts.selectdb.com"
        )

        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain

        vars["fdb_address"] = None
        if model.platform_fdb_id:
            fdb_svc = await FoundationDBPlatformService.get_service(
                self.request, self.session
            )
            fdb_model = await fdb_svc.get(model.platform_fdb_id)
            vars["fdb_cluster_name"] = fdb_model.name
            vars["fdb_namespace"] = await fdb_svc._resolve_namespace(fdb_model)
            doris_cid = getattr(project, "k8s_cluster_id", None) if project else None
            if fdb_model.project_id == model.project_id:
                fdb_project = project
            else:
                fdb_project = await fdb_svc.project(fdb_model)
            fdb_cid = getattr(fdb_project, "k8s_cluster_id", None) if fdb_project else None
            if doris_cid is not None and fdb_cid is not None and doris_cid != fdb_cid:
                vars["fdb_address"] = await fdb_svc._resolve_source_connection_string(
                    fdb_model, cross_cluster=True
                )

        if model.s3_storage_id:
            s3_svc = await S3StorageService.get_service(self.request, self.session)
            s3_storage = await s3_svc.get(model.s3_storage_id)
            vars["s3_region"] = s3_storage.region
            vars["s3_access_key"] = s3_storage.access_key
            vars["s3_endpoint"] = (
                s3_storage.endpoint_url or f"https://s3.{s3_storage.region}.amazonaws.com"
            )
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
                vars["s3_prefix"] = (
                    parts[1].strip("/") if len(parts) > 1 and parts[1].strip("/") else "doris"
                )
            else:
                vars["s3_bucket"] = ""
                vars["s3_prefix"] = "doris"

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
        self.populate_component_scheduling_vars(model, vars, component_labels)

        return vars

    async def _validate_stack_version(self, model: Any) -> None:
        """Ensure Doris (Disaggregated) is only deployed on Citadel stack >= 0.2.0."""
        stack = await self._resolve_cluster_stack(model)
        if not stack or not getattr(stack, "version", None):
            return
        try:
            sv = parse_semver(stack.version)
        except (ValueError, AttributeError):
            return
        if (sv.major, sv.minor) < (0, 2):
            raise FieldValidationError(
                field_location=["project_id"],
                message=(
                    f"Apache Doris (Disaggregated) requires Citadel stack 0.2.0 or higher "
                    f"(current cluster stack: {stack.version})."
                ),
            )

    @staticmethod
    def _normalize_s3_location(location: str | None) -> str:
        """Normalize an S3 location URI by stripping whitespace and trailing slashes."""
        if not location:
            return ""
        return location.strip().rstrip("/")

    @staticmethod
    def _build_update_candidate(
        model: DorisDisaggregatedPlatform, data: Any
    ) -> SimpleNamespace:
        """Merge explicitly supplied update fields onto the persisted model for validation."""
        merged = model.model_dump()
        if hasattr(data, "model_dump"):
            merged.update(data.model_dump(exclude_unset=True))
        else:
            for key in ("project_id", "s3_storage_id", "s3_location"):
                if hasattr(data, key):
                    val = getattr(data, key)
                    if val is not None:
                        merged[key] = val
        merged["id"] = model.id
        return SimpleNamespace(**merged)

    async def _validate_s3_location_uniqueness(self, model: Any) -> None:
        """Prevent multiple active Doris (Disaggregated) clusters from sharing the same S3 prefix."""
        if not getattr(model, "s3_storage_id", None) or not getattr(model, "s3_location", None):
            return
        normalized = self._normalize_s3_location(model.s3_location)
        if not normalized:
            return

        model_id = getattr(model, "id", None)
        stmt = (
            select(DorisDisaggregatedPlatform, DorisDisaggregatedPlatformState)
            .join(
                DorisDisaggregatedPlatformState,
                DorisDisaggregatedPlatformState.platform_id == DorisDisaggregatedPlatform.id,
            )
            .where(DorisDisaggregatedPlatform.s3_storage_id == model.s3_storage_id)
        )
        res = await self.session.exec(stmt)
        for existing, existing_state in res.all():
            if model_id is not None and existing.id == model_id:
                continue
            if not existing_state or not existing_state.active:
                continue
            if existing_state.status == "decommissioning":
                continue
            if self._normalize_s3_location(existing.s3_location) == normalized:
                raise FieldValidationError(
                    field_location=["s3_location"],
                    message=(
                        f"S3 location '{normalized}' is already used by active Doris (Disaggregated) "
                        f"cluster '{existing.name}'. Choose a unique S3 prefix to avoid data collision."
                    ),
                )

    @before_create
    async def _validate_on_create(self, model: DorisDisaggregatedPlatform) -> None:
        """Validate stack compatibility and S3 location uniqueness before creation."""
        await self._validate_stack_version(model)
        await self._validate_s3_location_uniqueness(model)

    @before_update
    async def _validate_on_update(
        self, model: DorisDisaggregatedPlatform, data: Any
    ) -> None:
        """Validate stack compatibility and S3 location uniqueness before update."""
        candidate = self._build_update_candidate(model, data)
        await self._validate_stack_version(candidate)
        await self._validate_s3_location_uniqueness(candidate)

    async def deploy(self, model: DorisDisaggregatedPlatform):
        """Ensure Doris (Disaggregated) credentials are generated, encrypted, and persisted before deploy."""
        updated = False
        if not model.admin_password:
            model.admin_password = encrypt_password(secrets.token_urlsafe(16))
            updated = True
        if not model.operator_password:
            model.operator_password = encrypt_password(secrets.token_urlsafe(16))
            updated = True
        if updated:
            self.session.add(model)
            coro = self.session.flush()
            if asyncio.iscoroutine(coro):
                await coro
        await super().deploy(model)

    async def _wait_ms_rollout_ready(
        self,
        model: DorisDisaggregatedPlatform,
        *,
        timeout_seconds: int = 300,
        poll_interval: int = 5,
        on_progress: Any = None,
    ) -> None:
        """Wait until the MetaService StatefulSet finishes rolling out with ready replicas."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        sts_name = self.ms_service_name(model)
        desired = max(1, int(model.ms_replicas or 1))
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        last_msg: str | None = None

        def _check() -> tuple[bool, str]:
            k8s_client = self._build_k8s_client(kubeconfig)
            apps_api = client.AppsV1Api(k8s_client)
            try:
                sts = apps_api.read_namespaced_stateful_set(name=sts_name, namespace=namespace)
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    return False, f"StatefulSet {sts_name} not found yet"
                return False, f"K8s API error: {exc.reason}"
            status = sts.status
            ready = int((status.ready_replicas if status else 0) or 0)
            updated = int((status.updated_replicas if status else 0) or 0)
            if ready >= desired and updated >= desired:
                return True, f"MetaService {sts_name} ready ({ready}/{desired})"
            return (
                False,
                f"Waiting for {sts_name} rollout (ready {ready}/{desired}, updated {updated}/{desired})",
            )

        while True:
            ready, msg = await asyncio.to_thread(_check)
            if msg != last_msg:
                last_msg = msg
                if on_progress:
                    await on_progress(msg)
            if ready:
                return
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for Doris MetaService '{sts_name}' ({msg})"
                )
            await asyncio.sleep(poll_interval)

    async def switch_fdb(
        self,
        model: DorisDisaggregatedPlatform,
        target_fdb_id: int,
        *,
        force: bool = False,
        wait_ready: bool = False,
        on_progress: Any = None,
    ) -> dict[str, Any]:
        """Re-point an existing Doris (Disaggregated) cluster to another unlocked FoundationDB cluster."""
        if target_fdb_id == model.platform_fdb_id:
            raise ValueError(
                "Doris (Disaggregated) cluster is already pointing to the selected FoundationDB cluster."
            )

        fdb_svc = await FoundationDBPlatformService.get_service(self.request, self.session)
        target_fdb = await fdb_svc.get(target_fdb_id)
        if target_fdb.is_replica:
            raise ValueError(
                f"Target FoundationDB cluster '{target_fdb.name}' is a locked DR replica. "
                "Promote it before switching Doris to it."
            )
        target_state = await fdb_svc.platform_state(target_fdb)
        if not target_state or not target_state.active:
            raise ValueError(
                f"Target FoundationDB cluster '{target_fdb.name}' is not active."
            )

        if not force and model.cloud_instance_id:
            check = await fdb_svc.check_doris_instance_exists(target_fdb, model.cloud_instance_id)
            if check.get("locked"):
                raise ValueError(
                    f"Target FoundationDB cluster '{target_fdb.name}' is locked (1038) and cannot serve Doris."
                )
            if check.get("available") and not check.get("exists"):
                raise ValueError(
                    f"Doris instance '{model.cloud_instance_id}' was not found in FoundationDB cluster "
                    f"'{target_fdb.name}'. Use force=true only if you understand the risk."
                )

        previous_fdb_id = model.platform_fdb_id
        model.platform_fdb_id = target_fdb.id
        self.session.add(model)
        await self.session.flush()

        doris_state = await self.platform_state(model)
        is_active = bool(doris_state and doris_state.active)
        if is_active:
            if on_progress:
                await on_progress(
                    f"Redeploying Doris (Disaggregated) '{model.name}' to use FoundationDB '{target_fdb.name}'..."
                )
            await self.deploy(model)
            if wait_ready:
                await self._wait_ms_rollout_ready(model, on_progress=on_progress)

        return {
            "status": "success",
            "previous_fdb_id": previous_fdb_id,
            "target_fdb_id": target_fdb.id,
            "target_fdb_name": target_fdb.name,
            "cloud_instance_id": model.cloud_instance_id,
            "redeployed": is_active,
        }

    async def restart_service(self, model: DorisDisaggregatedPlatform) -> dict:
        """Trigger a rolling restart of Doris (Disaggregated) FE, MS, and Compute Group StatefulSets."""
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
                logger.error(f"Failed to restart Doris (Disaggregated) cluster {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")

            if not restarted:
                raise RuntimeError(
                    f"No restartable workloads found for {model.name} in namespace {namespace}"
                )

            logger.info(f"Triggered rolling restart for {model.name}: {restarted}")
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)

    async def overview_spec(self, model: DorisDisaggregatedPlatform) -> ServiceOverviewSpec:
        """Return Kubernetes selectors for Doris (Disaggregated) service overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"app.doris.disaggregated.cluster={model.name}",
                f"job-name={model.name}-auth-init",
            ],
            service_label_selectors=[f"app.doris.disaggregated.cluster={model.name}"],
            service_names=[
                f"{model.name}-fe",
                f"{model.name}-fe-internal",
                f"{model.name}-ms",
                f"{model.name}-{model.compute_group_name}",
                f"{model.name}-{model.compute_group_name}-external",
                f"{model.name}-mysql-lb",
            ],
            pvc_label_selectors=[f"app.doris.disaggregated.cluster={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
