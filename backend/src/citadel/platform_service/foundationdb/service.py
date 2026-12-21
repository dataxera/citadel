# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
from copy import deepcopy
from datetime import datetime, timezone
import ipaddress
import json
import logging
import os
import re
from typing import Any, Optional
from urllib.parse import urlparse
from kubernetes import client
from kubernetes.stream import stream as k8s_stream
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from citadel.celery_app import app as celery_app
from citadel.crypto import decrypt_password
from citadel.fw.model import ts_now
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.project.model import Project
from citadel.service.s3_storage import S3StorageService
from citadel.tasks.tracker import create_task_run, sync_task_run
from .model import FoundationDBPlatform, FoundationDBPlatformState

logger = logging.getLogger(__name__)

FDB_OPERATOR_NAMESPACE = "fdb-operator"
FDB_OPERATOR_BLOB_SECRET_NAME = "fdb-blob-credentials"
FDB_BACKUP_JOB_CLUSTER_LABEL = "citadel.dataxera.com/fdb-backup-cluster"
FDB_BACKUP_NAME_LABEL = "citadel.dataxera.com/fdb-backup-name"
FDB_BACKUP_URL_ANNOTATION = "citadel.dataxera.com/fdb-backup-url"
FDB_BACKUP_FULL_NAME_ANNOTATION = "citadel.dataxera.com/fdb-backup-full-name"
FDB_DR_AGENT_LABEL = "citadel.dataxera.com/fdb-dr-agent"
FDB_DR_SOURCE_SECRET_SUFFIX = "dr-source-cluster"
FDB_DR_AGENT_DEPLOYMENT_SUFFIX = "dr-agent"
VALID_BACKUP_STATES = {"Running", "Paused", "Stopped"}


def build_fdb_promote_dr_state(
    *,
    source_id: int | None = None,
    source_name: str | None = None,
    target_name: str | None = None,
    source_cluster: dict[str, Any] | None = None,
    target_cluster: dict[str, Any] | None = None,
    dr_tag: str = "default",
    dr_agent_count: int = 2,
    repoint_dependents: bool = True,
    run_id: int | None = None,
    initial_message: str = "Waiting to start",
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step FoundationDB DR failover workflow."""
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
            "dr_tag": dr_tag or "default",
            "dr_agent_count": int(dr_agent_count or 2),
            "repoint_dependents": bool(repoint_dependents),
            "repointed_doris": [],
            "source_was_up": None,
            "failover_executed": False,
        },
        "steps": [
            {
                "key": "check_source_and_prepare_switch",
                "label": "Check source cluster & prepare DR switchover",
                "status": "pending",
                "message": initial_message,
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "wait_sync_and_failover",
                "label": "Wait for replication sync & execute FDB DR switch/abort",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "promote_cluster",
                "label": "Update cluster config, remove DR agents & deploy primary",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "wait_cluster_promoted",
                "label": "Wait for promoted FoundationDB cluster to become healthy",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "repoint_dependent_doris",
                "label": "Re-point dependent Apache Doris clusters to promoted primary",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "reconfigure_source_as_replica",
                "label": "Reconfigure source cluster as DR replica (if online)",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
        ],
    }


def _parse_fdb_doris_instances(raw_output: str) -> dict[str, Any]:
    """Parse `fdbcli` instance key range output for locked state and Doris cloud instance IDs."""
    text = raw_output or ""
    lower = text.lower()
    if "database is locked" in lower or "(1038)" in lower:
        return {
            "locked": True,
            "instances": [],
            "error": "Database is locked (1038)",
        }

    pattern = re.compile(r"\\x01\\x10instance\\x00\\x01\\x10([^\\'\s]+)\\x00\\x01")
    instances: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(text):
        instance_id = match.group(1).strip()
        if instance_id and instance_id not in seen:
            seen.add(instance_id)
            instances.append(instance_id)

    error_line: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("error:"):
            error_line = stripped
            break

    return {
        "locked": False,
        "instances": instances,
        "error": error_line,
    }


def _parse_fdbdr_status(raw_output: str) -> dict[str, Any]:
    """Parse human-readable output from `fdbdr status` into structured DR state fields."""
    text = (raw_output or "").strip()
    lower = text.lower()
    is_paused = "is paused" in lower
    is_complete = "is complete" in lower or "is a complete copy" in lower
    not_running = (
        "is not running" in lower
        or "no dr" in lower
        or "not started" in lower
    )
    is_running = (
        not is_paused
        and not not_running
        and (
            is_complete
            or bool(
                re.search(
                    r"\b(?:is running|running|is a differential copy|in progress)\b",
                    lower,
                )
            )
        )
    )

    restorable: bool | None = None
    if "not restorable" in lower:
        restorable = False
    elif is_complete or "is restorable" in lower or "restorable" in lower:
        restorable = True

    lag_seconds: float | None = None
    lag_match = re.search(
        r"The DR is\s+([0-9]+(?:\.[0-9]+)?)\s+seconds behind", text, re.IGNORECASE
    ) or re.search(r"([0-9]+(?:\.[0-9]+)?)\s+seconds behind", text, re.IGNORECASE)
    if lag_match:
        try:
            lag_seconds = float(lag_match.group(1))
        except ValueError:
            lag_seconds = None

    error_line: str | None = None
    for line in text.splitlines():
        line_stripped = line.strip()
        line_lower = line_stripped.lower()
        if any(
            token in line_lower
            for token in ("error:", "could not connect", "failed", "exception", "unable to")
        ):
            error_line = line_stripped
            break

    non_empty = [line.strip() for line in text.splitlines() if line.strip()]
    raw_summary = "\n".join(non_empty)[:500]
    return {
        "is_running": is_running,
        "is_paused": is_paused,
        "is_complete": is_complete,
        "not_running": not_running,
        "restorable": restorable,
        "lag_seconds": lag_seconds,
        "error": error_line,
        "raw_summary": raw_summary,
    }


def _inspect_fdb_cluster_cr(
    custom_api: Any, namespace: str, cluster_name: str
) -> dict[str, Any]:
    """Read a FoundationDBCluster CR and return normalized health and process-group metrics."""
    try:
        cr = custom_api.get_namespaced_custom_object(
            group="apps.foundationdb.org",
            version="v1beta2",
            namespace=namespace,
            plural="foundationdbclusters",
            name=cluster_name,
        )
    except client.exceptions.ApiException as exc:
        if exc.status == 404:
            return {}
        raise

    status = cr.get("status") or {}
    health = status.get("health") or {}
    desired = status.get("desiredProcessGroups")
    if desired is None:
        desired = len(status.get("processGroups") or [])
    reconciled = int(status.get("reconciledProcessGroups") or 0)
    return {
        "healthy": bool(health.get("healthy", False)),
        "available": bool(health.get("available", False)),
        "full_replication": bool(health.get("fullReplication", False)),
        "desired_process_groups": int(desired or 0),
        "reconciled_process_groups": reconciled,
        "connection_string": status.get("connectionString"),
    }


def _exec_in_dr_agent_pod(
    core_v1: Any, namespace: str, cluster_name: str, command: list[str]
) -> str:
    """Execute an argv command list inside a running/ready dr-agent pod for the given cluster."""
    pods = core_v1.list_namespaced_pod(
        namespace=namespace,
        label_selector=f"{FDB_DR_AGENT_LABEL}={cluster_name}",
    )
    items = getattr(pods, "items", None) or []
    ready_pods = []
    running_pods = []
    for pod in items:
        status = getattr(pod, "status", None)
        if not status or getattr(status, "phase", None) != "Running":
            continue
        running_pods.append(pod)
        container_statuses = getattr(status, "container_statuses", None) or []
        if any(getattr(cs, "ready", False) for cs in container_statuses):
            ready_pods.append(pod)

    chosen = ready_pods[0] if ready_pods else (running_pods[0] if running_pods else None)
    if not chosen or not getattr(chosen, "metadata", None):
        raise RuntimeError(
            f"No running dr-agent pod found for FoundationDB cluster '{cluster_name}' in namespace '{namespace}'"
        )

    output = k8s_stream(
        core_v1.connect_get_namespaced_pod_exec,
        chosen.metadata.name,
        namespace,
        container="dr-agent",
        command=command,
        stderr=True,
        stdin=False,
        stdout=True,
        tty=False,
    )
    return str(output or "")


def _rewrite_connection_string_for_cross_cluster(
    core_v1: Any, namespace: str, conn_str: str
) -> str:
    """Rewrite cluster-local coordinator DNS names in an FDB cluster file to routable Pod IPs."""
    if not conn_str or "@" not in conn_str:
        return conn_str
    prefix, addrs = conn_str.split("@", 1)
    pod_ip_by_name: dict[str, str] | None = None
    rewritten: list[str] = []

    for entry in addrs.split(","):
        raw_entry = entry.strip()
        if not raw_entry:
            continue
        if ":" not in raw_entry:
            rewritten.append(raw_entry)
            continue
        host, port = raw_entry.rsplit(":", 1)
        clean_host = host.strip("[]")
        try:
            ipaddress.ip_address(clean_host)
            rewritten.append(raw_entry)
            continue
        except ValueError:
            pass

        if pod_ip_by_name is None:
            pod_ip_by_name = {}
            try:
                pods = core_v1.list_namespaced_pod(namespace=namespace)
                for pod in getattr(pods, "items", None) or []:
                    meta = getattr(pod, "metadata", None)
                    status = getattr(pod, "status", None)
                    if meta and meta.name and status and status.pod_ip:
                        pod_ip_by_name[meta.name] = status.pod_ip
            except Exception as exc:
                logger.warning(
                    f"Failed to list pods in namespace '{namespace}' while rewriting FDB connection string: {exc}"
                )

        short_name = clean_host.split(".", 1)[0]
        resolved_ip = pod_ip_by_name.get(short_name)
        if not resolved_ip:
            try:
                endpoints = core_v1.read_namespaced_endpoints(
                    name=short_name, namespace=namespace
                )
                for subset in getattr(endpoints, "subsets", None) or []:
                    addresses = getattr(subset, "addresses", None) or []
                    if addresses and getattr(addresses[0], "ip", None):
                        resolved_ip = addresses[0].ip
                        break
            except Exception:
                resolved_ip = None

        if resolved_ip:
            rewritten.append(f"{resolved_ip}:{port}")
        else:
            rewritten.append(raw_entry)

    return f"{prefix}@{','.join(rewritten)}"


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
            "promoted_from_id",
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
            {
                "id": "replication",
                "label": "Disaster Recovery",
                "description": "Asynchronous cluster-to-cluster DR replication via FoundationDB dr_agent and fdbdr.",
                "order": 6,
                "fields": [
                    "is_replica",
                    "replica_source_id",
                    "dr_tag",
                    "dr_agent_count",
                    "replica_source_connection_string",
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
            "is_replica": {
                "order": 60,
                "type": "boolean",
                "label": "Deploy as DR Replica",
                "fieldset": "replication",
            },
            "replica_source_id": {
                "order": 61,
                "label": "Source Primary Cluster",
                "type": "relationship",
                "endpoint": "/api/v1/platform/foundationdb",
                "field": "id",
                "fieldset": "replication",
            },
            "dr_tag": {
                "order": 62,
                "label": "DR Tag",
                "fieldset": "replication",
            },
            "dr_agent_count": {
                "order": 63,
                "type": "range",
                "min": 1,
                "max": 8,
                "step": 1,
                "label": "DR Agent Replicas",
                "fieldset": "replication",
            },
            "replica_source_connection_string": {
                "order": 64,
                "label": "Source Connection String Override (Optional)",
                "placeholder": "Auto-resolved from source cluster",
                "column_span": 2,
                "fieldset": "replication",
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

        # Backfill nullable DR fields for legacy ORM-hydrated rows
        vars["is_replica"] = bool(model.is_replica)
        vars["dr_tag"] = (model.dr_tag or "default").strip() or "default"
        vars["dr_agent_count"] = model.dr_agent_count or 2
        vars["dr_source_connection_string"] = None
        if vars["is_replica"]:
            if model.replica_source_connection_string:
                vars["dr_source_connection_string"] = (
                    model.replica_source_connection_string.strip()
                )
            elif model.replica_source_id:
                try:
                    source_model = await self.get(model.replica_source_id)
                    vars["dr_source_connection_string"] = (
                        await self._resolve_source_connection_string(
                            source_model, target_model=model
                        )
                    )
                except Exception as exc:
                    logger.warning(
                        f"Could not resolve source connection string for FDB replica '{model.name}': {exc}"
                    )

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

    async def _is_cross_cluster_pair(
        self, source_model: FoundationDBPlatform, target_model: FoundationDBPlatform
    ) -> bool:
        """Return True when source and target FoundationDB clusters live on different K8s clusters."""
        source_project = await self.project(source_model)
        target_project = await self.project(target_model)
        src_cid = getattr(source_project, "k8s_cluster_id", None) if source_project else None
        tgt_cid = getattr(target_project, "k8s_cluster_id", None) if target_project else None
        return src_cid is not None and tgt_cid is not None and src_cid != tgt_cid

    async def _resolve_source_connection_string(
        self,
        source_model: FoundationDBPlatform,
        *,
        target_model: Optional[FoundationDBPlatform] = None,
        cross_cluster: Optional[bool] = None,
    ) -> Optional[str]:
        """Resolve a source FoundationDB cluster's connection string, rewriting DNS to Pod IPs across clusters."""
        source_kc = await self.kubeconfig(source_model)
        source_ns = await self._resolve_namespace(source_model)
        if cross_cluster is None and target_model is not None:
            cross_cluster = await self._is_cross_cluster_pair(source_model, target_model)

        def _fetch_from_k8s() -> Optional[str]:
            k8s_client = self._build_k8s_client(source_kc)
            custom_api = client.CustomObjectsApi(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)
            conn_str: Optional[str] = None
            try:
                cr_info = _inspect_fdb_cluster_cr(custom_api, source_ns, source_model.name)
                conn_str = cr_info.get("connection_string")
            except Exception as exc:
                logger.debug(
                    f"Could not read FoundationDBCluster CR for '{source_model.name}': {exc}"
                )
            if not conn_str:
                try:
                    cm = core_v1.read_namespaced_config_map(
                        name=f"{source_model.name}-config", namespace=source_ns
                    )
                    conn_str = ((getattr(cm, "data", None) or {}).get("cluster-file") or "").strip() or None
                except Exception as exc:
                    logger.debug(
                        f"Could not read ConfigMap {source_ns}/{source_model.name}-config: {exc}"
                    )
            if conn_str and cross_cluster:
                conn_str = _rewrite_connection_string_for_cross_cluster(
                    core_v1, source_ns, conn_str
                )
            return conn_str

        conn_str: Optional[str] = None
        try:
            conn_str = await asyncio.to_thread(_fetch_from_k8s)
        except Exception as exc:
            logger.debug(
                f"Failed to resolve live FDB connection string for '{source_model.name}': {exc}"
            )

        if not conn_str:
            state = await self.platform_state(source_model)
            if state and state.connection_string:
                try:
                    conn_str = decrypt_password(state.connection_string)
                except Exception:
                    conn_str = state.connection_string
                if conn_str and cross_cluster:
                    def _rewrite_cached() -> str:
                        k8s_client = self._build_k8s_client(source_kc)
                        core_v1 = client.CoreV1Api(k8s_client)
                        return _rewrite_connection_string_for_cross_cluster(
                            core_v1, source_ns, conn_str or ""
                        )

                    try:
                        conn_str = await asyncio.to_thread(_rewrite_cached)
                    except Exception as exc:
                        logger.debug(
                            f"Could not rewrite cached FDB connection string for '{source_model.name}': {exc}"
                        )
        return conn_str.strip() if conn_str else None

    async def delete_dr_resources(
        self, kubeconfig: Optional[str], namespace: str, cluster_name: str
    ) -> None:
        """Delete DR agent Deployment and source cluster-file Secret if present (ignoring 404)."""
        deploy_name = f"{cluster_name}-{FDB_DR_AGENT_DEPLOYMENT_SUFFIX}"
        secret_name = f"{cluster_name}-{FDB_DR_SOURCE_SECRET_SUFFIX}"

        def _delete() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            apps_api = client.AppsV1Api(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                apps_api.delete_namespaced_deployment(
                    name=deploy_name, namespace=namespace
                )
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise
            try:
                core_v1.delete_namespaced_secret(name=secret_name, namespace=namespace)
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise

        await asyncio.to_thread(_delete)

    async def upsert_dr_resources_for_reverse_switch(
        self,
        source_model: FoundationDBPlatform,
        new_primary_model: FoundationDBPlatform,
        *,
        dr_tag: str = "default",
        dr_agent_count: int = 2,
    ) -> None:
        """Create/update source cluster Secret and reverse dr-agent Deployment (without fdbdr start) for fdbdr switch."""
        source_kc = await self.kubeconfig(source_model)
        source_ns = await self._resolve_namespace(source_model)
        new_primary_conn = await self._resolve_source_connection_string(
            new_primary_model, target_model=source_model
        )
        if not new_primary_conn:
            raise RuntimeError(
                f"Could not resolve connection string for replica '{new_primary_model.name}' before DR switchover"
            )
        image, image_tag = await self.resolve_image(
            source_model, "foundationdb", "foundationdb/foundationdb", "7.1.38"
        )
        secret_name = f"{source_model.name}-{FDB_DR_SOURCE_SECRET_SUFFIX}"
        deploy_name = f"{source_model.name}-{FDB_DR_AGENT_DEPLOYMENT_SUFFIX}"
        labels = {
            "manager": "citadel",
            "app.kubernetes.io/instance": source_model.name,
            FDB_DR_AGENT_LABEL: source_model.name,
        }

        def _upsert() -> None:
            k8s_client = self._build_k8s_client(source_kc)
            core_v1 = client.CoreV1Api(k8s_client)
            apps_api = client.AppsV1Api(k8s_client)

            secret_body = client.V1Secret(
                api_version="v1",
                kind="Secret",
                metadata=client.V1ObjectMeta(
                    name=secret_name,
                    namespace=source_ns,
                    labels={
                        "manager": "citadel",
                        "app.kubernetes.io/instance": source_model.name,
                        "citadel.dataxera.com/fdb-dr-role": "source-cluster-file",
                    },
                ),
                type="Opaque",
                string_data={"cluster-file": new_primary_conn},
            )
            try:
                core_v1.read_namespaced_secret(name=secret_name, namespace=source_ns)
                core_v1.patch_namespaced_secret(
                    name=secret_name,
                    namespace=source_ns,
                    body={"stringData": {"cluster-file": new_primary_conn}},
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    core_v1.create_namespaced_secret(namespace=source_ns, body=secret_body)
                else:
                    raise

            dep_body = client.V1Deployment(
                api_version="apps/v1",
                kind="Deployment",
                metadata=client.V1ObjectMeta(
                    name=deploy_name,
                    namespace=source_ns,
                    labels=labels,
                ),
                spec=client.V1DeploymentSpec(
                    replicas=int(dr_agent_count or 2),
                    selector=client.V1LabelSelector(
                        match_labels={
                            "app.kubernetes.io/instance": source_model.name,
                            FDB_DR_AGENT_LABEL: source_model.name,
                        }
                    ),
                    template=client.V1PodTemplateSpec(
                        metadata=client.V1ObjectMeta(labels=labels),
                        spec=client.V1PodSpec(
                            containers=[
                                client.V1Container(
                                    name="dr-agent",
                                    image=f"{image}:{image_tag}",
                                    env=[
                                        client.V1EnvVar(
                                            name="DR_TAG",
                                            value=dr_tag or "default",
                                        ),
                                        client.V1EnvVar(
                                            name="FDB_SOURCE_CLUSTER_FILE",
                                            value="/var/fdb-source/cluster-file",
                                        ),
                                        client.V1EnvVar(
                                            name="FDB_DEST_CLUSTER_FILE",
                                            value="/var/fdb-dest/cluster-file",
                                        ),
                                    ],
                                    command=["/bin/sh", "-ec"],
                                    args=[
                                        'exec dr_agent -s "$FDB_SOURCE_CLUSTER_FILE" -d "$FDB_DEST_CLUSTER_FILE"'
                                    ],
                                    resources=client.V1ResourceRequirements(
                                        requests={"cpu": "100m", "memory": "256Mi"},
                                        limits={"cpu": "500m", "memory": "1Gi"},
                                    ),
                                    security_context=client.V1SecurityContext(
                                        run_as_user=0
                                    ),
                                    volume_mounts=[
                                        client.V1VolumeMount(
                                            name="fdb-source",
                                            mount_path="/var/fdb-source",
                                            read_only=True,
                                        ),
                                        client.V1VolumeMount(
                                            name="fdb-dest",
                                            mount_path="/var/fdb-dest",
                                            read_only=True,
                                        ),
                                    ],
                                )
                            ],
                            volumes=[
                                client.V1Volume(
                                    name="fdb-source",
                                    secret=client.V1SecretVolumeSource(
                                        secret_name=secret_name
                                    ),
                                ),
                                client.V1Volume(
                                    name="fdb-dest",
                                    config_map=client.V1ConfigMapVolumeSource(
                                        name=f"{source_model.name}-config"
                                    ),
                                ),
                            ],
                        ),
                    ),
                ),
            )
            try:
                apps_api.read_namespaced_deployment(name=deploy_name, namespace=source_ns)
                apps_api.replace_namespaced_deployment(
                    name=deploy_name, namespace=source_ns, body=dep_body
                )
            except client.exceptions.ApiException as exc:
                if exc.status == 404:
                    apps_api.create_namespaced_deployment(
                        namespace=source_ns, body=dep_body
                    )
                else:
                    raise

        await asyncio.to_thread(_upsert)

    async def _build_cluster_meta(
        self, cluster: FoundationDBPlatform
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
            "k8s_cluster_id": (
                k8s.id if k8s else (project.k8s_cluster_id if project else None)
            ),
            "k8s_cluster_name": k8s.name if k8s else None,
            "k8s_cluster_title": k8s.title if k8s else None,
        }

    async def create_replica(
        self,
        source_model: FoundationDBPlatform,
        *,
        target_name: str,
        target_title: Optional[str] = None,
        target_project_id: Optional[int] = None,
        dr_tag: str = "default",
        dr_agent_count: int = 2,
        replica_source_connection_string: Optional[str] = None,
        log_storage_size: Optional[str] = None,
        storage_size: Optional[str] = None,
        deploy: bool = True,
    ) -> FoundationDBPlatform:
        """Provision a new FoundationDB DR replica tracking an existing primary cluster."""
        if source_model.is_replica:
            raise ValueError(
                "Cannot create a DR replica from another DR replica; select a primary cluster."
            )

        clean_name = (target_name or "").strip()
        if not clean_name:
            raise ValueError("Target cluster name is required.")
        if len(clean_name) > 32:
            raise ValueError("Target cluster name cannot be longer than 32 characters.")

        replica_cluster = FoundationDBPlatform(
            project_id=target_project_id or source_model.project_id,
            name=clean_name,
            title=(target_title or "").strip()
            or f"{source_model.title or source_model.name} (DR Replica)",
            description=f"DR replica of {source_model.name} (tag: {dr_tag or 'default'})",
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
            log_storage_size=(log_storage_size or "").strip()
            or source_model.log_storage_size,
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
            is_replica=True,
            replica_source_id=source_model.id,
            dr_tag=dr_tag or "default",
            dr_agent_count=dr_agent_count or 2,
            replica_source_connection_string=replica_source_connection_string,
        )

        created = await self.create(replica_cluster)
        if deploy:
            await self.deploy(created)
        return created

    async def check_doris_instance_exists(
        self, model: FoundationDBPlatform, instance_id: str
    ) -> dict[str, Any]:
        """Inspect a FoundationDB cluster via fdbcli to verify it is unlocked and holds a Doris instance key."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        target_id = str(instance_id or "").strip()

        def _check() -> dict[str, Any]:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                pods = core_v1.list_namespaced_pod(
                    namespace=namespace,
                    label_selector=f"foundationdb.org/fdb-cluster-name={model.name}",
                )
            except Exception as exc:
                return {
                    "exists": False,
                    "locked": False,
                    "available": False,
                    "instances": [],
                    "error": f"Failed listing pods for '{model.name}': {exc}",
                }

            items = getattr(pods, "items", None) or []
            ready_pods = []
            running_pods = []
            for pod in items:
                status = getattr(pod, "status", None)
                if not status or getattr(status, "phase", None) != "Running":
                    continue
                running_pods.append(pod)
                statuses = getattr(status, "container_statuses", None) or []
                if any(getattr(cs, "ready", False) for cs in statuses):
                    ready_pods.append(pod)
            chosen = ready_pods[0] if ready_pods else (running_pods[0] if running_pods else None)
            if not chosen or not getattr(chosen, "metadata", None):
                return {
                    "exists": False,
                    "locked": False,
                    "available": False,
                    "instances": [],
                    "error": f"No running FoundationDB pod found for '{model.name}' in namespace '{namespace}'",
                }

            try:
                raw = k8s_stream(
                    core_v1.connect_get_namespaced_pod_exec,
                    chosen.metadata.name,
                    namespace,
                    container="foundationdb",
                    command=[
                        "fdbcli",
                        "--exec",
                        r'getrange "\x01\x10instance\x00" "\x01\x10instance\x01" 100',
                    ],
                    stderr=True,
                    stdin=False,
                    stdout=True,
                    tty=False,
                )
            except Exception as exc:
                return {
                    "exists": False,
                    "locked": False,
                    "available": False,
                    "instances": [],
                    "error": f"Failed executing fdbcli in '{chosen.metadata.name}': {exc}",
                }

            parsed = _parse_fdb_doris_instances(str(raw or ""))
            locked = bool(parsed["locked"])
            instances = parsed["instances"]
            err = parsed["error"]
            return {
                "exists": bool(not locked and target_id and target_id in instances),
                "locked": locked,
                "available": bool(locked or err is None),
                "instances": instances,
                "error": err,
            }

        return await asyncio.to_thread(_check)

    async def list_dependent_doris(
        self, model: FoundationDBPlatform
    ) -> list[dict[str, Any]]:
        """List active disaggregated Doris clusters pointing at this primary or a replica's source FDB."""
        # Local import avoids circular import between foundationdb.service and doris_disaggregated.service.
        from citadel.platform_service.doris_disaggregated.model import (
            DorisDisaggregatedPlatform,
            DorisDisaggregatedPlatformState,
        )

        target_fdb_id = (
            model.replica_source_id
            if (model.is_replica and model.replica_source_id)
            else model.id
        )
        if not target_fdb_id:
            return []

        stmt = (
            select(DorisDisaggregatedPlatform, DorisDisaggregatedPlatformState)
            .join(
                DorisDisaggregatedPlatformState,
                DorisDisaggregatedPlatformState.platform_id
                == DorisDisaggregatedPlatform.id,
            )
            .where(DorisDisaggregatedPlatform.platform_fdb_id == target_fdb_id)
        )
        res = await self.session.exec(stmt)
        rows = res.all()

        fdb_project = (
            await self.session.get(Project, model.project_id)
            if model.project_id
            else None
        )
        fdb_k8s_id = getattr(fdb_project, "k8s_cluster_id", None) if fdb_project else None

        dependents: list[dict[str, Any]] = []
        for doris, doris_state in rows:
            if not doris_state or not doris_state.active:
                continue
            if doris_state.status == "decommissioning":
                continue
            doris_project = (
                fdb_project
                if doris.project_id == model.project_id
                else (
                    await self.session.get(Project, doris.project_id)
                    if doris.project_id
                    else None
                )
            )
            doris_k8s_id = (
                getattr(doris_project, "k8s_cluster_id", None)
                if doris_project
                else None
            )
            same_k8s = (
                fdb_k8s_id is None
                or doris_k8s_id is None
                or fdb_k8s_id == doris_k8s_id
            )
            dependents.append(
                {
                    "id": doris.id,
                    "name": doris.name,
                    "title": doris.title,
                    "project_id": doris.project_id,
                    "cloud_instance_id": doris.cloud_instance_id,
                    "status": doris_state.status,
                    "same_k8s_cluster": same_k8s,
                }
            )
        return dependents

    async def start_promote(
        self,
        model: FoundationDBPlatform,
        *,
        repoint_dependents: bool = True,
    ) -> dict[str, Any]:
        """Enqueue a multi-step background FoundationDB DR failover/promotion workflow."""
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
                FoundationDBPlatform, model.replica_source_id
            )
            if source_cluster:
                source_name = source_cluster.name
                source_cluster_meta = await self._build_cluster_meta(source_cluster)
        target_cluster_meta = await self._build_cluster_meta(model)

        dr_state = build_fdb_promote_dr_state(
            source_id=model.replica_source_id,
            source_name=source_name,
            target_name=model.name,
            source_cluster=source_cluster_meta,
            target_cluster=target_cluster_meta,
            dr_tag=model.dr_tag or "default",
            dr_agent_count=model.dr_agent_count or 2,
            repoint_dependents=repoint_dependents,
            initial_message="Queued",
        )
        run = await create_task_run(
            self.session,
            task_type="foundationdb_failover",
            resource_type="foundationdb",
            resource_id=model.id,
            related_resource_type="foundationdb" if model.replica_source_id else None,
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
            "citadel.tasks.foundationdb_dr_tasks.execute_foundationdb_dr_task",
            args=[platform_id],
        )
        return dr_state

    async def resume_dr(self, model: FoundationDBPlatform) -> dict[str, Any]:
        """Resume an interrupted or failed FoundationDB DR promote workflow."""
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
            "citadel.tasks.foundationdb_dr_tasks.execute_foundationdb_dr_task",
            args=[platform_id],
        )
        return dr_state

    async def get_replication_status(
        self, model: FoundationDBPlatform
    ) -> dict[str, Any]:
        """Inspect live FoundationDBCluster CRs, dr-agent Deployment, and fdbdr status."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")

        replica_kc = await self.kubeconfig(model)
        replica_ns = await self._resolve_namespace(model)
        dr_tag = (model.dr_tag or "default").strip() or "default"
        dr_agent_desired = int(model.dr_agent_count or 2)

        source_model: Optional[FoundationDBPlatform] = None
        source_kc: Optional[str] = None
        source_ns: Optional[str] = None
        is_cross_cluster = False
        if model.replica_source_id:
            try:
                source_model = await self.get(model.replica_source_id)
                source_kc = await self.kubeconfig(source_model)
                source_ns = await self._resolve_namespace(source_model)
                is_cross_cluster = await self._is_cross_cluster_pair(source_model, model)
            except Exception as exc:
                logger.debug(
                    f"Could not load source FDB cluster {model.replica_source_id}: {exc}"
                )

        def _inspect() -> dict[str, Any]:
            replica_client = self._build_k8s_client(replica_kc)
            rep_custom = client.CustomObjectsApi(replica_client)
            rep_apps = client.AppsV1Api(replica_client)
            rep_core = client.CoreV1Api(replica_client)

            rep_info: dict[str, Any] = {}
            try:
                rep_info = _inspect_fdb_cluster_cr(rep_custom, replica_ns, model.name)
            except Exception as exc:
                logger.debug(f"Failed inspecting replica CR '{model.name}': {exc}")

            deploy_name = f"{model.name}-{FDB_DR_AGENT_DEPLOYMENT_SUFFIX}"
            agents_ready = 0
            agents_desired = dr_agent_desired
            deploy_exists = False
            try:
                dep = rep_apps.read_namespaced_deployment(
                    name=deploy_name, namespace=replica_ns
                )
                deploy_exists = True
                agents_ready = int((dep.status.ready_replicas if dep.status else 0) or 0)
                agents_desired = int(
                    (dep.spec.replicas if dep.spec and dep.spec.replicas is not None else dr_agent_desired)
                )
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    logger.debug(f"Failed reading DR agent deployment {deploy_name}: {exc}")

            parsed = {
                "is_running": False,
                "is_paused": False,
                "is_complete": False,
                "not_running": True,
                "restorable": None,
                "lag_seconds": None,
                "error": None,
                "raw_summary": "",
            }
            exec_error: Optional[str] = None
            if agents_ready > 0:
                try:
                    raw = _exec_in_dr_agent_pod(
                        rep_core,
                        replica_ns,
                        model.name,
                        [
                            "fdbdr",
                            "status",
                            "-s",
                            "/var/fdb-source/cluster-file",
                            "-d",
                            "/var/fdb-dest/cluster-file",
                            "-t",
                            dr_tag,
                        ],
                    )
                    parsed = _parse_fdbdr_status(raw)
                except Exception as exc:
                    exec_error = str(exc)

            src_info: dict[str, Any] = {}
            src_reachable = False
            if source_model and source_ns:
                try:
                    src_client = self._build_k8s_client(source_kc)
                    src_custom = client.CustomObjectsApi(src_client)
                    src_info = _inspect_fdb_cluster_cr(
                        src_custom, source_ns, source_model.name
                    )
                    src_reachable = bool(src_info)
                except Exception as exc:
                    logger.debug(
                        f"Could not reach source FDB cluster '{source_model.name}': {exc}"
                    )

            rep_healthy = bool(rep_info.get("healthy"))
            if agents_ready == 0:
                if deploy_exists and rep_healthy:
                    sync_state = "disconnected"
                    sync_message = "DR agent deployment has no ready pods."
                else:
                    sync_state = "initializing"
                    sync_message = "Waiting for replica cluster and DR agent pods to become ready."
            elif exec_error:
                sync_state = "disconnected"
                sync_message = f"Unable to execute fdbdr status: {exec_error}"
            elif parsed["is_paused"]:
                sync_state = "paused"
                sync_message = parsed["raw_summary"] or "DR replication is paused."
            elif parsed["is_running"] or parsed["is_complete"]:
                lag = parsed["lag_seconds"]
                if lag is not None and lag <= 5.0:
                    sync_state = "synchronized"
                    sync_message = f"DR stream is active and synchronized ({lag:.2f}s behind)."
                else:
                    sync_state = "catching_up"
                    sync_message = (
                        f"DR stream is catching up ({lag:.2f}s behind)."
                        if lag is not None
                        else "DR stream is running; synchronizing initial snapshot/mutation logs."
                    )
            elif parsed["error"]:
                sync_state = "disconnected"
                sync_message = parsed["error"]
            elif parsed["not_running"]:
                sync_state = "initializing"
                sync_message = parsed["raw_summary"] or "DR stream is initializing."
            else:
                sync_state = "unknown"
                sync_message = parsed["raw_summary"] or "Unable to determine DR status."

            return {
                "sync_state": sync_state,
                "sync_message": sync_message,
                "lag_seconds": parsed["lag_seconds"],
                "restorable": parsed["restorable"],
                "dr_status_detail": parsed["raw_summary"] or None,
                "dr_tag": dr_tag,
                "is_cross_cluster": is_cross_cluster,
                "dr_agents_ready": agents_ready,
                "dr_agents_desired": agents_desired,
                "source": {
                    "id": source_model.id if source_model else model.replica_source_id,
                    "name": source_model.name if source_model else None,
                    "title": source_model.title if source_model else None,
                    "reachable": src_reachable,
                    "healthy": bool(src_info.get("healthy", False)),
                    "reconciled_process_groups": src_info.get("reconciled_process_groups"),
                    "desired_process_groups": src_info.get("desired_process_groups"),
                },
                "replica": {
                    "id": model.id,
                    "name": model.name,
                    "title": model.title,
                    "healthy": rep_healthy,
                    "reconciled_process_groups": rep_info.get("reconciled_process_groups"),
                    "desired_process_groups": rep_info.get("desired_process_groups"),
                },
                "checked_at": ts_now().isoformat(),
            }

        return await asyncio.to_thread(_inspect)

    async def trigger_backup(
        self, model: FoundationDBPlatform, backup_name: Optional[str] = None
    ) -> dict[str, Any]:
        """Trigger an on-demand one-shot FoundationDB snapshot backup via a Kubernetes Job."""
        if model.is_replica:
            raise ValueError(
                "Cannot trigger backups on a DR replica cluster before promotion."
            )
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
                f"{FDB_DR_AGENT_LABEL}={model.name}",
            ],
            service_label_selectors=[
                f"foundationdb.org/fdb-cluster-name={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            pvc_label_selectors=[f"foundationdb.org/fdb-cluster-name={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
