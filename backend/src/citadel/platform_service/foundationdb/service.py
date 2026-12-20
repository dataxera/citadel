# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
from datetime import datetime, timezone
import json
import logging
import os
import re
from typing import Any, Optional
from urllib.parse import urlparse
from kubernetes import client
from citadel.crypto import decrypt_password
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.service.s3_storage import S3StorageService
from .model import FoundationDBPlatform, FoundationDBPlatformState

logger = logging.getLogger(__name__)

FDB_OPERATOR_NAMESPACE = "fdb-operator"
FDB_OPERATOR_BLOB_SECRET_NAME = "fdb-blob-credentials"
FDB_BACKUP_JOB_CLUSTER_LABEL = "citadel.dataxera.com/fdb-backup-cluster"
FDB_BACKUP_NAME_LABEL = "citadel.dataxera.com/fdb-backup-name"
FDB_BACKUP_URL_ANNOTATION = "citadel.dataxera.com/fdb-backup-url"
FDB_BACKUP_FULL_NAME_ANNOTATION = "citadel.dataxera.com/fdb-backup-full-name"
VALID_BACKUP_STATES = {"Running", "Paused", "Stopped"}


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
        return super().internal_fields() + [
            "backup_state",
            "restore_source_cluster",
            "restore_backup_destination",
            "restore_s3_storage_id",
            "restore_backup_name",
            "restore_key_ranges",
        ]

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
                    "controller_cluster_role",
                    "controller_deployment_method",
                    "cluster_controller_count",
                    "controller_cpu_request",
                    "controller_cpu_limit",
                    "controller_mem_request",
                    "controller_mem_limit",
                ],
            },
            {
                "id": "log_resources",
                "label": "Log Processes",
                "description": "Write-ahead transaction log servers (tlog) that durably persist committed mutations and serve as FDB coordinators.",
                "order": 2,
                "fields": [
                    "log_cluster_role",
                    "log_deployment_method",
                    "log_count",
                    "log_cpu_request",
                    "log_cpu_limit",
                    "log_mem_request",
                    "log_mem_limit",
                    "log_storage_size",
                ],
            },
            {
                "id": "storage_resources",
                "label": "Storage Processes",
                "description": "Stateful key-value storage servers that hold database shards on persistent volumes and serve read queries.",
                "order": 3,
                "fields": [
                    "storage_cluster_role",
                    "storage_deployment_method",
                    "storage_count",
                    "storage_cpu_request",
                    "storage_cpu_limit",
                    "storage_mem_request",
                    "storage_mem_limit",
                    "storage_size",
                ],
            },
            {
                "id": "stateless_resources",
                "label": "Stateless Processes",
                "description": "Stateless workers running commit proxies, GRV proxies, resolvers, ratekeeper, and data distributor roles.",
                "order": 4,
                "fields": [
                    "stateless_cluster_role",
                    "stateless_deployment_method",
                    "stateless_count",
                    "stateless_cpu_request",
                    "stateless_cpu_limit",
                    "stateless_mem_request",
                    "stateless_mem_limit",
                ],
            },
            {
                "id": "backup",
                "label": "Backup",
                "description": "Continuous S3 backups managed by the FoundationDB operator and on-demand snapshot configuration.",
                "order": 5,
                "fields": [
                    "enable_backup",
                    "backup_destination",
                    "s3_storage_id",
                    "backup_snapshot_period_seconds",
                    "backup_agent_count",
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

        return {
            **super().widgets(),
            **cls.placement_widgets("controller", "Controller", 9.5),
            **cls.placement_widgets("log", "Log", 19.5),
            **cls.placement_widgets("storage", "Storage", 29.5),
            **cls.placement_widgets("stateless", "Stateless", 39.5),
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
            "enable_backup": {
                "order": 50,
                "type": "boolean",
                "label": "Enable Continuous Backup",
                "fieldset": "backup",
            },
            "backup_destination": {
                "order": 51,
                "label": "Backup S3 Location",
                "type": "s3-location",
                "scheme": "s3",
                "path_label": "Backup Path",
                "path_placeholder": "e.g. foundationdb/backups",
                "fieldset": "backup",
                "column_span": 2,
                "storage_field": "s3_storage_id",
                "merged_fields": ["s3_storage_id"],
            },
            "s3_storage_id": {
                "order": 52,
                "fieldset": "backup",
            },
            "backup_snapshot_period_seconds": {
                "order": 53,
                "type": "select",
                "label": "Snapshot Interval",
                "fieldset": "backup",
                "options": [
                    {"value": 3600, "label": "Every 1 hour (3600s)"},
                    {"value": 21600, "label": "Every 6 hours (21600s)"},
                    {"value": 43200, "label": "Every 12 hours (43200s)"},
                    {"value": 86400, "label": "Every 24 hours (86400s)"},
                    {"value": 604800, "label": "Every 7 days (604800s)"},
                ],
            },
            "backup_agent_count": {
                "order": 54,
                "type": "range",
                "min": 1,
                "max": 8,
                "step": 1,
                "label": "Backup Agent Replicas",
                "fieldset": "backup",
            },
        }

    async def template_vars(self, model: FoundationDBPlatform) -> dict:
        """Resolves template variables required to render FoundationDB manifests."""
        vars = model.model_dump()
        vars["image"], vars["image_tag"] = await self.resolve_image(
            model, "foundationdb", "foundationdb/foundationdb", "7.1.38"
        )
        vars["sidecar_image"], vars["sidecar_image_tag"] = await self.resolve_image(
            model,
            "foundationdb",
            "foundationdb/foundationdb-kubernetes-sidecar",
            "7.1.38-1",
            image_key="sidecar",
        )
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model,
            "foundationdb",
            "main",
            "ghcr.io/dataxera/citadel/charts",
            "foundationdb",
            "0.1.0",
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
        self.populate_component_scheduling_vars(
            model,
            vars,
            [
                (
                    comp,
                    {
                        "foundationdb.org/fdb-cluster-name": model.name,
                        "foundationdb.org/fdb-process-class": pclass,
                    },
                )
                for comp, pclass in (
                    ("controller", "cluster_controller"),
                    ("log", "log"),
                    ("storage", "storage"),
                    ("stateless", "stateless"),
                )
            ],
        )

        # Resolve S3 backup blobstore configuration
        vars["backup_snapshot_period_seconds"] = model.backup_snapshot_period_seconds or 86400
        vars["backup_agent_count"] = model.backup_agent_count or 2
        vars["backup_state"] = model.backup_state or "Running"
        vars["backup_blob_account_name"] = None
        vars["backup_bucket"] = None
        vars["backup_continuous_name"] = None
        vars["backup_blob_url_parameters"] = []
        vars["backup_blob_credentials_json"] = None

        if model.backup_destination and model.s3_storage_id:
            s3_storage, secret_key = await self._load_s3_storage(model.s3_storage_id)
            cfg = self._build_blobstore_config(
                s3_storage,
                model.backup_destination,
                f"{model.name}-continuous",
                secret_key=secret_key,
            )
            vars["backup_blob_account_name"] = cfg["account_name"]
            vars["backup_bucket"] = cfg["bucket"]
            vars["backup_continuous_name"] = cfg["backup_name"]
            vars["backup_blob_url_parameters"] = cfg["url_parameters"]
            vars["backup_blob_credentials_json"] = cfg["credentials_json"]

        # Resolve S3 restore blobstore configuration
        vars["restore_blob_account_name"] = None
        vars["restore_bucket"] = None
        vars["restore_blob_url_parameters"] = []
        vars["restore_blob_credentials_json"] = None
        vars["restore_key_ranges_list"] = []

        if model.restore_backup_destination and model.restore_s3_storage_id and model.restore_backup_name:
            restore_s3, restore_secret = await self._load_s3_storage(model.restore_s3_storage_id)
            rcfg = self._build_blobstore_config(
                restore_s3,
                model.restore_backup_destination,
                model.restore_backup_name,
                secret_key=restore_secret,
            )
            vars["restore_blob_account_name"] = rcfg["account_name"]
            vars["restore_bucket"] = rcfg["bucket"]
            vars["restore_backup_name"] = rcfg["backup_name"]
            vars["restore_blob_url_parameters"] = rcfg["url_parameters"]
            vars["restore_blob_credentials_json"] = rcfg["credentials_json"]
            if model.restore_key_ranges:
                try:
                    parsed_ranges = json.loads(model.restore_key_ranges)
                    if isinstance(parsed_ranges, list):
                        vars["restore_key_ranges_list"] = parsed_ranges
                except (TypeError, ValueError):
                    pass

        return vars

    async def _load_s3_storage(self, s3_storage_id: int) -> tuple[Any, str]:
        """Fetch an S3Storage record and decrypt its secret key."""
        s3_svc = S3StorageService(self.request, self.session)
        s3_storage = await s3_svc.get(s3_storage_id)
        secret_key = ""
        if s3_storage.secret_key:
            try:
                secret_key = decrypt_password(s3_storage.secret_key)
            except Exception:
                secret_key = s3_storage.secret_key
        return s3_storage, secret_key

    @staticmethod
    def _build_blobstore_config(
        s3_storage: Any,
        destination: str,
        backup_name: str,
        secret_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Build FoundationDB blobstore accountName, bucket, urlParameters, URL, and credentials JSON."""
        stripped = destination.strip().removeprefix("s3://").strip("/")
        bucket, _, prefix = stripped.partition("/")
        prefix = prefix.strip("/")
        clean_backup_name = backup_name.strip("/")
        if prefix and not clean_backup_name.startswith(f"{prefix}/"):
            full_backup_name = f"{prefix}/{clean_backup_name}"
        else:
            full_backup_name = clean_backup_name

        endpoint_url = getattr(s3_storage, "endpoint_url", None)
        region = getattr(s3_storage, "region", None) or "us-east-1"
        verify_ssl = getattr(s3_storage, "verify_ssl", True)
        access_key = getattr(s3_storage, "access_key", "") or ""

        if endpoint_url and endpoint_url.strip():
            parsed = urlparse(endpoint_url.strip())
            host = parsed.hostname or parsed.netloc
            is_http = parsed.scheme.lower() == "http"
            port = parsed.port or (80 if is_http else 443)
        else:
            host = f"s3.{region}.amazonaws.com"
            port = 443
            is_http = False

        account_name = f"{access_key}@{host}:{port}"
        credential_key = f"{access_key}@{host}"
        url_parameters: list[str] = []
        if is_http or not verify_ssl:
            url_parameters.append("sc=0")
        if region:
            url_parameters.append(f"region={region}")

        query_parts = [f"bucket={bucket}"] + url_parameters
        blobstore_url = f"blobstore://{account_name}/{full_backup_name}?{'&'.join(query_parts)}"
        credentials_json = json.dumps(
            {
                "accounts": {
                    credential_key: {"secret": secret_key or ""},
                    account_name: {"secret": secret_key or ""},
                }
            },
            indent=2,
        )

        return {
            "account_name": account_name,
            "credential_key": credential_key,
            "bucket": bucket,
            "prefix": prefix,
            "backup_name": full_backup_name,
            "url_parameters": url_parameters,
            "blobstore_url": blobstore_url,
            "credentials_json": credentials_json,
        }

    async def _sync_operator_blob_credentials(
        self, kubeconfig: Optional[str], account_name: str, secret_key: str
    ) -> None:
        """Upsert an S3 account into fdb-operator/fdb-blob-credentials without overwriting other accounts."""
        def _sync() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            accounts: dict[str, dict[str, str]] = {}
            secret_exists = False
            try:
                existing = core_v1.read_namespaced_secret(
                    name=FDB_OPERATOR_BLOB_SECRET_NAME,
                    namespace=FDB_OPERATOR_NAMESPACE,
                )
                secret_exists = True
                raw_b64 = (existing.data or {}).get("credentials")
                if raw_b64:
                    decoded = base64.b64decode(raw_b64).decode("utf-8")
                    parsed = json.loads(decoded)
                    if isinstance(parsed, dict) and isinstance(parsed.get("accounts"), dict):
                        accounts = dict(parsed["accounts"])
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    logger.warning(
                        f"Could not read {FDB_OPERATOR_NAMESPACE}/{FDB_OPERATOR_BLOB_SECRET_NAME}: {exc}"
                    )
                    return
            except Exception as exc:
                logger.warning(f"Failed parsing existing FDB blob credentials secret: {exc}")

            accounts[account_name] = {"secret": secret_key}
            if "@" in account_name:
                user_part, host_part = account_name.split("@", 1)
                if ":" in host_part and not host_part.startswith("["):
                    accounts[f"{user_part}@{host_part.rsplit(':', 1)[0]}"] = {"secret": secret_key}
            merged_json = json.dumps({"accounts": accounts}, indent=2)

            if secret_exists:
                core_v1.patch_namespaced_secret(
                    name=FDB_OPERATOR_BLOB_SECRET_NAME,
                    namespace=FDB_OPERATOR_NAMESPACE,
                    body={"stringData": {"credentials": merged_json}},
                )
            else:
                body = client.V1Secret(
                    api_version="v1",
                    kind="Secret",
                    metadata=client.V1ObjectMeta(
                        name=FDB_OPERATOR_BLOB_SECRET_NAME,
                        namespace=FDB_OPERATOR_NAMESPACE,
                        labels={"manager": "citadel"},
                    ),
                    type="Opaque",
                    string_data={"credentials": merged_json},
                )
                try:
                    core_v1.create_namespaced_secret(
                        namespace=FDB_OPERATOR_NAMESPACE,
                        body=body,
                    )
                except client.exceptions.ApiException as exc:
                    if exc.status == 409:
                        core_v1.patch_namespaced_secret(
                            name=FDB_OPERATOR_BLOB_SECRET_NAME,
                            namespace=FDB_OPERATOR_NAMESPACE,
                            body={"stringData": {"credentials": merged_json}},
                        )
                    else:
                        logger.warning(
                            f"Failed creating {FDB_OPERATOR_NAMESPACE}/{FDB_OPERATOR_BLOB_SECRET_NAME}: {exc}"
                        )

        await asyncio.to_thread(_sync)

    async def _ensure_namespace_backup_secret(
        self,
        kubeconfig: Optional[str],
        namespace: str,
        secret_name: str,
        cluster_name: str,
        credentials_json: str,
    ) -> None:
        """Create or update the per-cluster FDB blob credentials Secret in the cluster namespace."""
        def _upsert() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                core_v1.read_namespaced_secret(name=secret_name, namespace=namespace)
                core_v1.patch_namespaced_secret(
                    name=secret_name,
                    namespace=namespace,
                    body={"stringData": {"credentials": credentials_json}},
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    body = client.V1Secret(
                        api_version="v1",
                        kind="Secret",
                        metadata=client.V1ObjectMeta(
                            name=secret_name,
                            namespace=namespace,
                            labels={
                                "manager": "citadel",
                                "foundationdb.org/fdb-cluster-name": cluster_name,
                            },
                        ),
                        type="Opaque",
                        string_data={"credentials": credentials_json},
                    )
                    core_v1.create_namespaced_secret(namespace=namespace, body=body)
                else:
                    raise RuntimeError(f"Failed to upsert backup secret: {exc.reason}") from exc

        await asyncio.to_thread(_upsert)

    async def deploy(self, model: FoundationDBPlatform):
        """Sync operator blobstore credentials if S3 backup/restore is configured, then deploy manifests."""
        kubeconfig = await self.kubeconfig(model)
        if model.backup_destination and model.s3_storage_id:
            s3_storage, secret_key = await self._load_s3_storage(model.s3_storage_id)
            cfg = self._build_blobstore_config(
                s3_storage,
                model.backup_destination,
                f"{model.name}-continuous",
                secret_key=secret_key,
            )
            await self._sync_operator_blob_credentials(
                kubeconfig, cfg["account_name"], secret_key
            )
        if model.restore_backup_destination and model.restore_s3_storage_id and model.restore_backup_name:
            restore_s3, restore_secret = await self._load_s3_storage(model.restore_s3_storage_id)
            rcfg = self._build_blobstore_config(
                restore_s3,
                model.restore_backup_destination,
                model.restore_backup_name,
                secret_key=restore_secret,
            )
            await self._sync_operator_blob_credentials(
                kubeconfig, rcfg["account_name"], restore_secret
            )
        return await super().deploy(model)

    @staticmethod
    def _serialize_continuous_backup(cr: dict[str, Any]) -> dict[str, Any]:
        """Serialize a FoundationDBBackup CR into an API-friendly dictionary."""
        metadata = cr.get("metadata") or {}
        spec = cr.get("spec") or {}
        status = cr.get("status") or {}
        blob_cfg = spec.get("blobStoreConfiguration") or {}
        details = status.get("backupDetails") or {}

        desired_state = spec.get("backupState") or "Running"
        is_running = bool(details.get("running", False))
        is_paused = bool(details.get("paused", False))
        if is_paused or desired_state == "Paused":
            phase = "paused"
        elif desired_state == "Stopped":
            phase = "stopped"
        elif is_running:
            phase = "running"
        else:
            phase = "pending"

        snapshot_time = details.get("snapshotTime")
        return {
            "name": metadata.get("name"),
            "namespace": metadata.get("namespace"),
            "creation_timestamp": metadata.get("creationTimestamp"),
            "cluster_name": spec.get("clusterName"),
            "trigger_type": "continuous",
            "backup_state": desired_state,
            "phase": phase,
            "running": is_running,
            "paused": is_paused,
            "agent_count": status.get("agentCount", 0),
            "desired_agent_count": spec.get("agentCount", 2),
            "deployment_configured": bool(status.get("deploymentConfigured", False)),
            "snapshot_period_seconds": spec.get("snapshotPeriodSeconds"),
            "snapshot_time": snapshot_time,
            "backup_name": blob_cfg.get("backupName"),
            "bucket": blob_cfg.get("bucket"),
            "destination_path": details.get("url"),
            "started_at": metadata.get("creationTimestamp"),
            "stopped_at": None,
            "error": None,
        }

    @staticmethod
    def _serialize_backup_job(job: Any) -> dict[str, Any]:
        """Serialize a Kubernetes Job created for an on-demand FoundationDB backup."""
        meta = job.metadata
        status = job.status
        labels = meta.labels or {}
        annotations = meta.annotations or {}

        if getattr(status, "succeeded", 0) and status.succeeded > 0:
            phase = "completed"
        elif getattr(status, "failed", 0) and status.failed > 0:
            phase = "failed"
        elif getattr(status, "active", 0) and status.active > 0:
            phase = "running"
        else:
            phase = "pending"

        error_msg = None
        for cond in (getattr(status, "conditions", None) or []):
            if getattr(cond, "type", None) == "Failed" and getattr(cond, "status", None) == "True":
                error_msg = getattr(cond, "message", None) or getattr(cond, "reason", None)
                break

        def _iso(dt: Any) -> Optional[str]:
            if dt is None:
                return None
            return dt.isoformat() if hasattr(dt, "isoformat") else str(dt)

        backup_full_name = (
            annotations.get(FDB_BACKUP_FULL_NAME_ANNOTATION)
            or labels.get(FDB_BACKUP_NAME_LABEL)
            or meta.name
        )

        return {
            "name": meta.name,
            "namespace": meta.namespace,
            "creation_timestamp": _iso(meta.creation_timestamp),
            "cluster_name": labels.get(FDB_BACKUP_JOB_CLUSTER_LABEL),
            "trigger_type": "manual",
            "phase": phase,
            "backup_name": backup_full_name,
            "started_at": _iso(getattr(status, "start_time", None)),
            "stopped_at": _iso(getattr(status, "completion_time", None)),
            "destination_path": annotations.get(FDB_BACKUP_URL_ANNOTATION),
            "error": error_msg,
        }

    @staticmethod
    def _serialize_restore_cr(cr: dict[str, Any]) -> dict[str, Any]:
        """Serialize a FoundationDBRestore CR into an API-friendly dictionary."""
        metadata = cr.get("metadata") or {}
        spec = cr.get("spec") or {}
        status = cr.get("status") or {}
        blob_cfg = spec.get("blobStoreConfiguration") or {}
        return {
            "name": metadata.get("name"),
            "namespace": metadata.get("namespace"),
            "creation_timestamp": metadata.get("creationTimestamp"),
            "destination_cluster_name": spec.get("destinationClusterName"),
            "backup_name": blob_cfg.get("backupName"),
            "bucket": blob_cfg.get("bucket"),
            "running": bool(status.get("running", False)),
            "state": status.get("state") or ("Running" if status.get("running") else "Pending"),
            "key_ranges": spec.get("keyRanges") or [],
        }

    async def list_backups(self, model: FoundationDBPlatform) -> dict[str, Any]:
        """List continuous FoundationDBBackup status, on-demand snapshot Jobs, and FoundationDBRestore CRs."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _list() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            batch_api = client.BatchV1Api(k8s_client)

            continuous_backup = None
            try:
                cr = custom_api.get_namespaced_custom_object(
                    group="apps.foundationdb.org",
                    version="v1beta2",
                    namespace=namespace,
                    plural="foundationdbbackups",
                    name=f"{model.name}-backup",
                )
                continuous_backup = self._serialize_continuous_backup(cr)
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    logger.warning(
                        f"Failed to read FoundationDBBackup for {model.name}: {exc}"
                    )

            manual_backups: list[dict[str, Any]] = []
            try:
                jobs = batch_api.list_namespaced_job(
                    namespace=namespace,
                    label_selector=f"{FDB_BACKUP_JOB_CLUSTER_LABEL}={model.name}",
                )
                for job in jobs.items or []:
                    manual_backups.append(self._serialize_backup_job(job))
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise RuntimeError(f"Failed to list backup jobs: {exc.reason}") from exc

            manual_backups.sort(
                key=lambda b: b.get("started_at") or b.get("creation_timestamp") or "",
                reverse=True,
            )

            backups: list[dict[str, Any]] = []
            if continuous_backup and continuous_backup.get("backup_name"):
                backups.append(continuous_backup)
            backups.extend(manual_backups)

            restores: list[dict[str, Any]] = []
            try:
                raw_restores = custom_api.list_namespaced_custom_object(
                    group="apps.foundationdb.org",
                    version="v1beta2",
                    namespace=namespace,
                    plural="foundationdbrestores",
                )
                for item in raw_restores.get("items") or []:
                    if (item.get("spec") or {}).get("destinationClusterName") == model.name:
                        restores.append(self._serialize_restore_cr(item))
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    logger.warning(
                        f"Failed to list FoundationDBRestore CRs for {model.name}: {exc}"
                    )

            return {
                "continuous_backup": continuous_backup,
                "backups": backups,
                "restores": restores,
            }

        return await asyncio.to_thread(_list)

    async def get_backup(self, model: FoundationDBPlatform, backup_name: str) -> dict[str, Any]:
        """Fetch details of either the continuous FoundationDBBackup CR or an on-demand backup Job."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _get() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            if backup_name == f"{model.name}-backup":
                custom_api = client.CustomObjectsApi(k8s_client)
                try:
                    cr = custom_api.get_namespaced_custom_object(
                        group="apps.foundationdb.org",
                        version="v1beta2",
                        namespace=namespace,
                        plural="foundationdbbackups",
                        name=backup_name,
                    )
                    return self._serialize_continuous_backup(cr)
                except client.exceptions.ApiException as exc:
                    if exc.status == 404:
                        raise FileNotFoundError(
                            f"Backup '{backup_name}' not found"
                        ) from exc
                    raise RuntimeError(f"Failed to fetch backup: {exc.reason}") from exc

            batch_api = client.BatchV1Api(k8s_client)
            try:
                job = batch_api.read_namespaced_job(name=backup_name, namespace=namespace)
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raise FileNotFoundError(f"Backup '{backup_name}' not found") from exc
                raise RuntimeError(f"Failed to fetch backup job: {exc.reason}") from exc

            cluster_label = (job.metadata.labels or {}).get(FDB_BACKUP_JOB_CLUSTER_LABEL)
            if cluster_label != model.name:
                raise ValueError(
                    f"Backup '{backup_name}' does not belong to cluster '{model.name}'"
                )
            return self._serialize_backup_job(job)

        return await asyncio.to_thread(_get)

    async def trigger_backup(
        self, model: FoundationDBPlatform, backup_name: Optional[str] = None
    ) -> dict[str, Any]:
        """Trigger an on-demand one-shot FoundationDB snapshot backup via a Kubernetes Job."""
        if not model.backup_destination or not model.s3_storage_id:
            raise ValueError(
                "Configure an S3 backup destination and S3 storage before triggering a backup."
            )

        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        image, image_tag = await self.resolve_image(
            model, "foundationdb", "foundationdb/foundationdb", "7.1.38"
        )
        s3_storage, secret_key = await self._load_s3_storage(model.s3_storage_id)

        raw_name = (backup_name or "").strip()
        if not raw_name:
            raw_name = f"backup-{datetime.now(tz=timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        sanitized = re.sub(r"[^a-z0-9-]+", "-", raw_name.lower()).strip("-") or "backup"
        job_name = f"{model.name}-{sanitized}"[:63].rstrip("-")

        cfg = self._build_blobstore_config(
            s3_storage,
            model.backup_destination,
            raw_name,
            secret_key=secret_key,
        )
        secret_name = f"{model.name}-backup-s3-secret"
        await self._sync_operator_blob_credentials(kubeconfig, cfg["account_name"], secret_key)
        await self._ensure_namespace_backup_secret(
            kubeconfig, namespace, secret_name, model.name, cfg["credentials_json"]
        )

        def _create_job() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            batch_api = client.BatchV1Api(k8s_client)
            job_body = {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "metadata": {
                    "name": job_name,
                    "namespace": namespace,
                    "labels": {
                        "manager": "citadel",
                        FDB_BACKUP_JOB_CLUSTER_LABEL: model.name,
                        "foundationdb.org/fdb-cluster-name": model.name,
                    },
                    "annotations": {
                        FDB_BACKUP_URL_ANNOTATION: cfg["blobstore_url"],
                        FDB_BACKUP_FULL_NAME_ANNOTATION: cfg["backup_name"],
                    },
                },
                "spec": {
                    "backoffLimit": 1,
                    "template": {
                        "metadata": {
                            "labels": {
                                "manager": "citadel",
                                FDB_BACKUP_JOB_CLUSTER_LABEL: model.name,
                            }
                        },
                        "spec": {
                            "restartPolicy": "Never",
                            "containers": [
                                {
                                    "name": "fdbbackup",
                                    "image": f"{image}:{image_tag}",
                                    "command": [
                                        "fdbbackup",
                                        "start",
                                        "-C",
                                        "/var/fdb-config/cluster-file",
                                        "-t",
                                        sanitized,
                                        "-d",
                                        cfg["blobstore_url"],
                                        "-w",
                                    ],
                                    "env": [
                                        {
                                            "name": "FDB_CLUSTER_FILE",
                                            "value": "/var/fdb-config/cluster-file",
                                        },
                                        {
                                            "name": "FDB_BLOB_CREDENTIALS",
                                            "value": "/var/backup-credentials/credentials",
                                        },
                                        {
                                            "name": "FDB_TLS_CA_FILE",
                                            "value": "/etc/pki/tls/certs/ca-bundle.crt",
                                        },
                                    ],
                                    "volumeMounts": [
                                        {
                                            "name": "fdb-config",
                                            "mountPath": "/var/fdb-config",
                                            "readOnly": True,
                                        },
                                        {
                                            "name": "backup-credentials",
                                            "mountPath": "/var/backup-credentials",
                                            "readOnly": True,
                                        },
                                    ],
                                }
                            ],
                            "volumes": [
                                {
                                    "name": "fdb-config",
                                    "configMap": {
                                        "name": f"{model.name}-config",
                                    },
                                },
                                {
                                    "name": "backup-credentials",
                                    "secret": {
                                        "secretName": secret_name,
                                    },
                                },
                            ],
                        },
                    },
                },
            }
            try:
                batch_api.create_namespaced_job(namespace=namespace, body=job_body)
                logger.info(f"Triggered FoundationDB snapshot backup job {job_name} for {model.name}")
                return {
                    "status": "success",
                    "job_name": job_name,
                    "backup_name": raw_name,
                    "full_backup_name": cfg["backup_name"],
                }
            except client.exceptions.ApiException as exc:
                logger.error(f"Failed to trigger FoundationDB backup job: {exc}")
                raise RuntimeError(f"Failed to trigger backup: {exc.reason}") from exc

        return await asyncio.to_thread(_create_job)

    async def update_backup_state(
        self, model: FoundationDBPlatform, target_state: str
    ) -> dict[str, Any]:
        """Update the desired backupState (Running/Paused/Stopped) on the FoundationDBBackup CR."""
        if target_state not in VALID_BACKUP_STATES:
            raise ValueError(
                f"Invalid backup_state '{target_state}'. Must be one of: {', '.join(sorted(VALID_BACKUP_STATES))}"
            )
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        desired_agent_count = 0 if target_state == "Stopped" else (model.backup_agent_count or 2)

        def _patch() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                custom_api.patch_namespaced_custom_object(
                    group="apps.foundationdb.org",
                    version="v1beta2",
                    namespace=namespace,
                    plural="foundationdbbackups",
                    name=f"{model.name}-backup",
                    body={
                        "spec": {
                            "backupState": target_state,
                            "agentCount": desired_agent_count,
                        }
                    },
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raise FileNotFoundError(
                        f"Continuous backup resource '{model.name}-backup' not found. Enable continuous backup and deploy first."
                    ) from exc
                raise RuntimeError(f"Failed to update backup state: {exc.reason}") from exc

        await asyncio.to_thread(_patch)
        model.backup_state = target_state
        self.session.add(model)
        await self.session.flush()
        return {"status": "success", "backup_state": target_state}

    async def delete_backup(
        self, model: FoundationDBPlatform, backup_name: str
    ) -> dict[str, Any]:
        """Delete an on-demand FoundationDB backup Job belonging to this cluster."""
        if backup_name == f"{model.name}-backup":
            raise ValueError(
                "Cannot delete the continuous FoundationDBBackup resource here. Use Stop/Pause or disable continuous backup in Configuration."
            )
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)

        def _delete() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            batch_api = client.BatchV1Api(k8s_client)
            try:
                job = batch_api.read_namespaced_job(name=backup_name, namespace=namespace)
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    raise FileNotFoundError(f"Backup '{backup_name}' not found") from exc
                raise RuntimeError(f"Failed to read backup job: {exc.reason}") from exc

            cluster_label = (job.metadata.labels or {}).get(FDB_BACKUP_JOB_CLUSTER_LABEL)
            if cluster_label != model.name:
                raise ValueError(
                    f"Backup '{backup_name}' does not belong to cluster '{model.name}'"
                )

            try:
                batch_api.delete_namespaced_job(
                    name=backup_name,
                    namespace=namespace,
                    propagation_policy="Background",
                )
            except client.exceptions.ApiException as exc:
                raise RuntimeError(f"Failed to delete backup job: {exc.reason}") from exc

            return {"status": "deleted", "backup_name": backup_name}

        return await asyncio.to_thread(_delete)

    async def restore_from_backup(
        self,
        source_model: FoundationDBPlatform,
        *,
        target_name: str,
        target_title: Optional[str] = None,
        target_project_id: Optional[int] = None,
        backup_name: Optional[str] = None,
        log_storage_size: Optional[str] = None,
        storage_size: Optional[str] = None,
        key_ranges: Optional[list[dict[str, str]]] = None,
        deploy: bool = True,
    ) -> FoundationDBPlatform:
        """Provision a new FoundationDB cluster restored from an S3 backup via FoundationDBRestore."""
        if not source_model.backup_destination or not source_model.s3_storage_id:
            raise ValueError(
                "Source FoundationDB cluster does not have an S3 backup destination configured."
            )

        clean_name = (target_name or "").strip()
        if not clean_name:
            raise ValueError("target_name is required")
        if len(clean_name) > 32:
            raise ValueError("target_name cannot exceed 32 characters")

        resolved_backup_name = (backup_name or "").strip() or f"{source_model.name}-continuous"
        if key_ranges is not None:
            for kr in key_ranges:
                if not isinstance(kr, dict) or not kr.get("start") or not kr.get("end"):
                    raise ValueError("Each key range must specify non-empty 'start' and 'end'")

        new_cluster = FoundationDBPlatform(
            name=clean_name,
            title=(target_title or "").strip() or f"{source_model.title or source_model.name} (Restored)",
            project_id=target_project_id or source_model.project_id,
            redundancy_mode=source_model.redundancy_mode,
            cluster_controller_count=source_model.cluster_controller_count,
            controller_cpu_request=source_model.controller_cpu_request,
            controller_cpu_limit=source_model.controller_cpu_limit,
            controller_mem_request=source_model.controller_mem_request,
            controller_mem_limit=source_model.controller_mem_limit,
            log_count=source_model.log_count,
            log_cpu_request=source_model.log_cpu_request,
            log_cpu_limit=source_model.log_cpu_limit,
            log_mem_request=source_model.log_mem_request,
            log_mem_limit=source_model.log_mem_limit,
            log_storage_size=(log_storage_size or "").strip() or source_model.log_storage_size,
            storage_count=source_model.storage_count,
            storage_cpu_request=source_model.storage_cpu_request,
            storage_cpu_limit=source_model.storage_cpu_limit,
            storage_mem_request=source_model.storage_mem_request,
            storage_mem_limit=source_model.storage_mem_limit,
            storage_size=(storage_size or "").strip() or source_model.storage_size,
            stateless_count=source_model.stateless_count,
            stateless_cpu_request=source_model.stateless_cpu_request,
            stateless_cpu_limit=source_model.stateless_cpu_limit,
            stateless_mem_request=source_model.stateless_mem_request,
            stateless_mem_limit=source_model.stateless_mem_limit,
            controller_cluster_role=source_model.controller_cluster_role,
            controller_deployment_method=source_model.controller_deployment_method,
            log_cluster_role=source_model.log_cluster_role,
            log_deployment_method=source_model.log_deployment_method,
            storage_cluster_role=source_model.storage_cluster_role,
            storage_deployment_method=source_model.storage_deployment_method,
            stateless_cluster_role=source_model.stateless_cluster_role,
            stateless_deployment_method=source_model.stateless_deployment_method,
            enable_backup=False,
            backup_agent_count=source_model.backup_agent_count or 2,
            restore_source_cluster=source_model.name,
            restore_backup_destination=source_model.backup_destination,
            restore_s3_storage_id=source_model.s3_storage_id,
            restore_backup_name=resolved_backup_name,
            restore_key_ranges=json.dumps(key_ranges) if key_ranges else None,
        )

        created = await self.create(new_cluster)
        if deploy:
            await self.deploy(created)
        return created

    async def restart_service(self, model: FoundationDBPlatform) -> dict:
        """Trigger a rolling restart of FoundationDB pods via the FoundationDBCluster CR."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                custom_api.patch_namespaced_custom_object(
                    group="apps.foundationdb.org",
                    version="v1beta2",
                    namespace=namespace,
                    plural="foundationdbclusters",
                    name=model.name,
                    body={
                        "spec": {
                            "processes": {
                                "general": {
                                    "podTemplate": {
                                        "metadata": {
                                            "annotations": {
                                                "kubectl.kubernetes.io/restartedAt": restarted_at
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    },
                )
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart FoundationDB {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")
            return {"status": "success", "restarted": [f"FoundationDBCluster/{model.name}"]}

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
