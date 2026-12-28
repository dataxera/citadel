# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
from copy import deepcopy
from datetime import datetime, timezone
import logging
import os
from typing import Any, Optional

from kubernetes import client
from kubernetes.stream import stream as k8s_stream
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select

from citadel.celery_app import app as celery_app
from citadel.fw.model import ts_now
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.project.model import Project
from citadel.tasks.tracker import create_task_run, sync_task_run

from .model import KafkaPlatform, KafkaPlatformState

logger = logging.getLogger(__name__)

MM2_GROUP = "kafka.strimzi.io"
MM2_VERSION = "v1"
MM2_PLURAL = "kafkamirrormaker2s"

DEFAULT_TOPICS_EXCLUDE = r".*[\-\.]internal,.*\.replica,__.*,mm2-.*"
DEFAULT_GROUPS_EXCLUDE = r"console-consumer-.*,connect-.*,__.*"


def _build_strimzi_jvm_options(model: KafkaPlatform) -> dict[str, Any]:
    """Build Strimzi-native spec.kafka.jvmOptions dict from KafkaPlatform JVM fields."""
    xms_mb = int(float(model.jvm_xms_gb or 1.0) * 1024)
    xmx_mb = int(float(model.jvm_xmx_gb or 1.0) * 1024)
    direct_mb = int(float(model.jvm_max_direct_memory_gb or 0.5) * 1024)

    xx_opts: dict[str, str] = {
        "MaxDirectMemorySize": f"{direct_mb}m",
    }
    for token in (model.jvm_extra_opts or "").split():
        if not token.startswith("-XX:"):
            continue
        body = token[4:]
        if body.startswith("+"):
            xx_opts[body[1:]] = "true"
        elif body.startswith("-"):
            xx_opts[body[1:]] = "false"
        elif "=" in body:
            k, v = body.split("=", 1)
            if k:
                xx_opts[k] = v

    return {
        "-Xms": f"{xms_mb}m",
        "-Xmx": f"{xmx_mb}m",
        "-XX": xx_opts,
    }


def build_promote_dr_state(
    *,
    source_id: int | None = None,
    source_name: str | None = None,
    target_name: str | None = None,
    source_cluster: dict[str, Any] | None = None,
    target_cluster: dict[str, Any] | None = None,
    replication_policy: str = "identity",
    reconfigure_source_as_replica: bool = True,
    run_id: int | None = None,
    initial_message: str = "Waiting to start",
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step Kafka DR failover/promotion workflow."""
    now = ts_now().isoformat()
    steps = [
        {
            "key": "check_source_and_drain_lag",
            "label": "Check source cluster & wait for replication lag to drain",
            "status": "pending",
            "message": initial_message,
            "updated_at": now,
            "attempts": 0,
        },
        {
            "key": "stop_mm2_and_promote",
            "label": "Stop MirrorMaker 2 & promote replica to primary",
            "status": "pending",
            "message": "Waiting for previous step",
            "updated_at": now,
            "attempts": 0,
        },
        {
            "key": "wait_mm2_stopped_and_healthy",
            "label": "Verify MirrorMaker 2 stopped & Kafka brokers healthy",
            "status": "pending",
            "message": "Waiting for previous step",
            "updated_at": now,
            "attempts": 0,
        },
    ]
    if reconfigure_source_as_replica:
        steps.append(
            {
                "key": "reconfigure_source_as_replica",
                "label": "Reconfigure old source as DR replica (if online)",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            }
        )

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
            "replication_policy": replication_policy,
            "reconfigure_source_as_replica": reconfigure_source_as_replica,
            "source_was_up": None,
        },
        "steps": steps,
    }


def _parse_kafka_offsets_output(raw: str) -> dict[str, int]:
    """Parse kafka-get-offsets.sh output (topic:partition:offset) into total end offset per topic."""
    totals: dict[str, int] = {}
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        parts = line.rsplit(":", 2)
        if len(parts) != 3:
            continue
        topic, _partition, offset_str = parts
        try:
            offset = int(offset_str)
        except ValueError:
            continue
        totals[topic] = totals.get(topic, 0) + max(0, offset)
    return totals


def _exec_kafka_offsets(
    core_v1: client.CoreV1Api, namespace: str, pod_name: str
) -> dict[str, int]:
    """Execute kafka-get-offsets.sh on a broker pod and return summed end offsets per topic."""
    cmd = [
        "/opt/kafka/bin/kafka-get-offsets.sh",
        "--bootstrap-server",
        "localhost:9092",
        "--exclude-internal-topics",
    ]
    output = k8s_stream(
        core_v1.connect_get_namespaced_pod_exec,
        pod_name,
        namespace,
        command=cmd,
        stderr=True,
        stdin=False,
        stdout=True,
        tty=False,
        _request_timeout=20,
    )
    return _parse_kafka_offsets_output(output)


def _find_ready_broker_pod(
    core_v1: client.CoreV1Api, namespace: str, cluster_name: str
) -> tuple[str | None, int]:
    """Return the first ready Kafka broker pod name and total ready broker count."""
    pods = core_v1.list_namespaced_pod(
        namespace=namespace,
        label_selector=f"strimzi.io/cluster={cluster_name},strimzi.io/kind=Kafka",
    )
    ready_names: list[str] = []
    for pod in pods.items or []:
        if not pod.metadata or not pod.metadata.name:
            continue
        if pod.status and pod.status.phase == "Running":
            if any(c.ready for c in (pod.status.container_statuses or [])):
                ready_names.append(pod.metadata.name)
    ready_names.sort()
    return (ready_names[0] if ready_names else None), len(ready_names)


def _inspect_mm2_cr(
    custom_api: client.CustomObjectsApi, namespace: str, mm2_name: str
) -> dict[str, Any] | None:
    """Inspect a Strimzi KafkaMirrorMaker2 custom resource and return its normalized status."""
    try:
        cr = custom_api.get_namespaced_custom_object(
            group=MM2_GROUP,
            version=MM2_VERSION,
            namespace=namespace,
            plural=MM2_PLURAL,
            name=mm2_name,
        )
    except client.exceptions.ApiException as exc:
        if exc.status == 404:
            return None
        raise

    status = cr.get("status") or {}
    conditions = status.get("conditions") or []
    ready = False
    ready_message = None
    for cond in conditions:
        if cond.get("type") == "Ready":
            ready = str(cond.get("status", "")).lower() == "true"
            ready_message = cond.get("message") or cond.get("reason")
            break

    connectors_raw = status.get("connectors") or []
    connectors: list[dict[str, Any]] = []
    for conn in connectors_raw:
        c_state = (conn.get("connector") or {}).get("state") or "UNKNOWN"
        tasks = conn.get("tasks") or []
        tasks_running = sum(
            1 for t in tasks if (t.get("state") or "").upper() == "RUNNING"
        )
        connectors.append(
            {
                "name": conn.get("name") or "unknown",
                "state": c_state.upper(),
                "tasks_total": len(tasks),
                "tasks_running": tasks_running,
                "worker_id": (conn.get("connector") or {}).get("worker_id"),
            }
        )

    return {
        "name": mm2_name,
        "ready": ready,
        "ready_message": ready_message,
        "replicas": int(status.get("replicas") or 0),
        "observed_generation": status.get("observedGeneration"),
        "connectors": connectors,
    }


def _is_internal_topic(topic: str) -> bool:
    """Return True for Kafka, Strimzi, or MirrorMaker 2 internal topics."""
    if not topic:
        return True
    if topic.startswith("__") or topic.startswith("mm2-"):
        return True
    if topic == "heartbeats" or topic.endswith(".heartbeats"):
        return True
    if topic.endswith(".internal") or topic.endswith("-internal") or topic.endswith(".replica"):
        return True
    if (
        topic.endswith("-mm2-configs")
        or topic.endswith("-mm2-offsets")
        or topic.endswith("-mm2-status")
    ):
        return True
    return False


def _compute_sync_state(
    *,
    mm2_info: dict[str, Any] | None,
    source_reachable: bool,
    target_ready_brokers: int,
    total_lag_messages: int | None,
    source_user_topics_count: int | None = None,
    source_offsets_error: str | None = None,
) -> tuple[str, str]:
    """Compute high-level sync_state and message for a Kafka DR replica."""
    if not mm2_info:
        return "initializing", "MirrorMaker 2 resource is not yet created."
    if target_ready_brokers < 1:
        return "initializing", "Target Kafka brokers are not ready yet."
    if not source_reachable:
        return "disconnected", "Source Kafka cluster is unreachable."

    connectors = mm2_info.get("connectors") or []
    if connectors:
        failed = [c["name"] for c in connectors if c.get("state") == "FAILED"]
        if failed:
            return "disconnected", f"Failed connector(s): {', '.join(failed)}."
        not_running = [c["name"] for c in connectors if c.get("state") != "RUNNING"]
        if not_running:
            return "initializing", f"Waiting for connector(s): {', '.join(not_running)}."
    elif not mm2_info.get("ready"):
        return "initializing", mm2_info.get("ready_message") or "MirrorMaker 2 is starting."

    if total_lag_messages is None:
        if source_offsets_error:
            return (
                "unknown",
                f"MirrorMaker 2 is running, but reading source topic offsets failed: {source_offsets_error}",
            )
        return "unknown", "MirrorMaker 2 is running; waiting for source topic offset metrics."
    if total_lag_messages == 0:
        if source_user_topics_count == 0:
            return "synchronized", "Healthy — no user topics on source cluster yet."
        if source_user_topics_count is not None:
            return "synchronized", f"All {source_user_topics_count} user topic(s) are caught up."
        return "synchronized", "All replicated topics are caught up."
    return "catching_up", f"Replicating backlog ({total_lag_messages:,} messages behind)."


class KafkaPlatformService(PlatformService[KafkaPlatform]):
    """Platform service for Apache Kafka."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[KafkaPlatformState] = KafkaPlatformState

    @classmethod
    def model_class(cls) -> type[KafkaPlatform]:
        """Returns the model class managed by this service."""
        return KafkaPlatform

    @classmethod
    def service_path(cls) -> str:
        """Returns the REST path prefix for this service."""
        return "/platform/kafka"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Hide internal DR fields from standard create and edit forms."""
        return [*super().internal_fields(), "promoted_from_id"]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Apache Kafka configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title"],
            },
            {
                "id": "resources",
                "label": "Resources & Scaling",
                "description": "Broker replicas, CPU/memory allocations, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "cluster_role",
                    "deployment_method",
                    "replica_count",
                    "cpu_request",
                    "cpu_limit",
                    "mem_request",
                    "mem_limit",
                    "jvm_xms_gb",
                    "jvm_xmx_gb",
                    "jvm_max_direct_memory_gb",
                    "jvm_extra_opts",
                ],
            },
            {
                "id": "storage",
                "label": "Storage",
                "description": "Persistent volume size for Kafka log segments.",
                "order": 2,
                "fields": ["storage_size"],
            },
            {
                "id": "networking",
                "label": "Networking & Properties",
                "description": "External LoadBalancer exposure and additional broker properties.",
                "order": 3,
                "fields": ["enable_loadbalancer", "additional_properties"],
            },
            {
                "id": "disaster_recovery",
                "label": "Disaster Recovery",
                "description": "MirrorMaker 2 cross-cluster or same-cluster DR replication settings.",
                "order": 4,
                "fields": [
                    "is_replica",
                    "replica_source_id",
                    "replication_policy",
                    "replica_source_bootstrap",
                    "topics_pattern",
                    "topics_exclude_pattern",
                    "groups_pattern",
                    "groups_exclude_pattern",
                    "sync_group_offsets",
                    "mm2_replicas",
                ],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Provides UI configuration widgets for metadata rendering."""
        return {
            **super().widgets(),
            **cls.placement_widgets(order_base=5.0),
            "storage_size": {"order": 7, "label": "Storage Size"},
            "replica_count": {
                "order": 10,
                "type": "range",
                "min": 1,
                "max": 9,
                "step": 1,
            },
            "cpu_request": {
                "order": 11,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
            },
            "cpu_limit": {
                "order": 12,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
            },
            "mem_request": {
                "order": 13,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Memory Request (Gi)",
            },
            "mem_limit": {
                "order": 14,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Memory Limit (Gi)",
            },
            "jvm_xms_gb": {
                "order": 14.1,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "JVM Initial Heap -Xms (Gi)",
            },
            "jvm_xmx_gb": {
                "order": 14.2,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "JVM Max Heap -Xmx (Gi)",
            },
            "jvm_max_direct_memory_gb": {
                "order": 14.3,
                "type": "range",
                "min": 0.5,
                "max": 16,
                "step": 0.5,
                "label": "JVM Max Direct Memory (Gi)",
            },
            "jvm_extra_opts": {
                "order": 14.4,
                "label": "JVM Performance Options",
                "column_span": 2,
            },
            "enable_loadbalancer": {
                "order": 15,
                "type": "boolean",
                "label": "Enable Load Balancer",
            },
            "additional_properties": {
                "order": 100,
                "label": "Additional Properties",
                "type": "key-value",
            },
            "is_replica": {
                "order": 110,
                "type": "boolean",
                "label": "DR Replica Cluster",
            },
            "replica_source_id": {
                "order": 111,
                "label": "Replica Source",
                "type": "relationship",
                "endpoint": "/api/v1/platform/kafka",
                "display_field": "name",
                "value_field": "id",
            },
            "replication_policy": {
                "order": 112,
                "label": "Replication Policy",
                "type": "select",
                "options": [
                    {"value": "identity", "label": "Identity (Same Topic Names)"},
                    {"value": "default", "label": "Default (Source-Prefixed Topics)"},
                ],
            },
            "replica_source_bootstrap": {
                "order": 113,
                "label": "Source Bootstrap Override",
                "column_span": 2,
            },
            "topics_pattern": {
                "order": 114,
                "label": "Topics Pattern (Regex)",
            },
            "topics_exclude_pattern": {
                "order": 115,
                "label": "Topics Exclude Pattern (Regex)",
            },
            "groups_pattern": {
                "order": 116,
                "label": "Consumer Groups Pattern (Regex)",
            },
            "groups_exclude_pattern": {
                "order": 117,
                "label": "Consumer Groups Exclude Pattern (Regex)",
            },
            "sync_group_offsets": {
                "order": 118,
                "type": "boolean",
                "label": "Sync Consumer Group Offsets",
            },
            "mm2_replicas": {
                "order": 119,
                "type": "range",
                "min": 1,
                "max": 5,
                "step": 1,
                "label": "MirrorMaker 2 Replicas",
            },
        }

    async def template_vars(self, model: KafkaPlatform) -> dict:
        """Resolves template variables required for rendering manifests."""
        vars = model.model_dump()
        self.populate_scheduling_vars(
            model, vars, pod_labels={"strimzi.io/cluster": model.name}
        )
        vars["image"], vars["image_tag"] = await self.resolve_image(
            model, "kafka", "ghcr.io/kagesenshi/citadel/kafka", "4.0.0-rev.1"
        )
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "kafka", "main", "ghcr.io/kagesenshi/citadel/charts", "kafka", "0.1.3"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version
        vars["override_image"] = True
        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain
        vars["strimzi_jvm_options"] = _build_strimzi_jvm_options(model)

        # Safe defaults for legacy rows with NULL DR columns
        vars["is_replica"] = bool(model.is_replica)
        vars["replication_policy"] = model.replication_policy or "identity"
        vars["topics_pattern"] = model.topics_pattern or ".*"
        vars["topics_exclude_pattern"] = (
            model.topics_exclude_pattern or DEFAULT_TOPICS_EXCLUDE
        )
        vars["groups_pattern"] = model.groups_pattern or ".*"
        vars["groups_exclude_pattern"] = (
            model.groups_exclude_pattern or DEFAULT_GROUPS_EXCLUDE
        )
        vars["sync_group_offsets"] = (
            True if model.sync_group_offsets is None else bool(model.sync_group_offsets)
        )
        vars["mm2_replicas"] = int(model.mm2_replicas or 1)
        vars["is_cross_cluster"] = False
        vars["is_cross_cluster_cilium"] = False
        vars["replica_source_cluster"] = None
        vars["replica_source_namespace"] = None
        vars["replica_source_broker_count"] = 0
        vars["replica_source_ca_crt"] = None

        if vars["is_replica"] and model.replica_source_id:
            source_model = await self.get(model.replica_source_id)
            source_ns = await self._resolve_namespace(source_model)
            is_cross_cluster = await self._is_cross_cluster_pair(source_model, model)
            is_cross_cluster_cilium = bool(
                is_cross_cluster and not model.replica_source_bootstrap
            )
            if self._decommissioning and is_cross_cluster_cilium:
                if await self._has_sibling_cross_cluster_replica(model):
                    is_cross_cluster_cilium = False

            vars["replica_source_cluster"] = source_model.name
            vars["replica_source_namespace"] = source_ns
            vars["replica_source_broker_count"] = int(source_model.replica_count or 3)
            vars["is_cross_cluster"] = is_cross_cluster
            vars["is_cross_cluster_cilium"] = is_cross_cluster_cilium

            if model.replica_source_bootstrap:
                vars["replica_source_bootstrap"] = model.replica_source_bootstrap
            elif is_cross_cluster_cilium:
                vars["replica_source_bootstrap"] = (
                    f"{source_model.name}-kafka-repl-bootstrap.{source_ns}.svc.cluster.local:9095"
                )
            else:
                vars["replica_source_bootstrap"] = (
                    f"{source_model.name}-kafka-bootstrap.{source_ns}.svc.cluster.local:9093"
                )

            if not self._decommissioning:
                ca_crt = await self._fetch_primary_ca_cert(source_model)
                vars["replica_source_ca_crt"] = ca_crt

        return vars

    async def _is_cross_cluster_pair(
        self, source_model: KafkaPlatform, target_model: KafkaPlatform
    ) -> bool:
        """Return True if source and target Kafka clusters live on different K8s clusters."""
        try:
            source_project = await self.project(source_model)
            target_project = await self.project(target_model)
        except Exception:
            return False
        src_cid = getattr(source_project, "k8s_cluster_id", None) if source_project else None
        tgt_cid = getattr(target_project, "k8s_cluster_id", None) if target_project else None
        return src_cid is not None and tgt_cid is not None and src_cid != tgt_cid

    async def _has_sibling_cross_cluster_replica(self, model: KafkaPlatform) -> bool:
        """Return True if another active replica on the same K8s cluster shares the shadow Services."""
        if not model.replica_source_id:
            return False
        try:
            replica_project = await self.project(model)
            k8s_cluster_id = getattr(replica_project, "k8s_cluster_id", None)
            if k8s_cluster_id is None:
                return False
            stmt = (
                select(KafkaPlatform)
                .join(Project, Project.id == KafkaPlatform.project_id)
                .join(
                    KafkaPlatformState,
                    KafkaPlatformState.platform_id == KafkaPlatform.id,
                )
                .where(KafkaPlatform.id != model.id)
                .where(KafkaPlatform.is_replica == True)  # noqa: E712
                .where(KafkaPlatform.replica_source_id == model.replica_source_id)
                .where(Project.k8s_cluster_id == k8s_cluster_id)
                .where(KafkaPlatformState.active == True)  # noqa: E712
            )
            res = await self.session.exec(stmt)
            siblings = [s for s in res.all() if not s.replica_source_bootstrap]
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
                    logger.info(
                        f"Created namespace {namespace} for cross-cluster Cilium shadow Services"
                    )
                else:
                    raise

        await asyncio.to_thread(_create_if_missing)

    async def _delete_cilium_repl_services(
        self,
        kubeconfig: str | None,
        source_ns: str,
        source_name: str,
        broker_count: int,
    ) -> None:
        """Delete stale Cilium replication shadow Services for a source Kafka cluster."""
        service_names = [f"{source_name}-kafka-repl-bootstrap"] + [
            f"{source_name}-kafka-repl-{i}" for i in range(max(0, broker_count))
        ]

        def _delete() -> None:
            k8s_client = self._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            for svc_name in service_names:
                try:
                    core_v1.delete_namespaced_service(
                        name=svc_name, namespace=source_ns
                    )
                    logger.info(f"Deleted stale Cilium Service {source_ns}/{svc_name}")
                except client.exceptions.ApiException as exc:
                    if exc.status != 404:
                        raise

        await asyncio.to_thread(_delete)

    async def _fetch_primary_ca_cert(
        self, source_model: KafkaPlatform
    ) -> str | None:
        """Fetch ca.crt from the primary Kafka cluster's cert-manager TLS secret."""
        source_kubeconfig = await self.kubeconfig(source_model)
        source_ns = await self._resolve_namespace(source_model)

        def _fetch() -> str | None:
            k8s_client = self._build_k8s_client(source_kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            secret_name = f"{source_model.name}-tls"
            try:
                sec = core_v1.read_namespaced_secret(
                    name=secret_name, namespace=source_ns
                )
                if sec.data and "ca.crt" in sec.data:
                    return base64.b64decode(sec.data["ca.crt"]).decode("utf-8")
            except Exception as exc:
                logger.warning(
                    f"Could not read CA secret {secret_name} in {source_ns}: {exc}"
                )
            return None

        try:
            return await asyncio.to_thread(_fetch)
        except Exception as exc:
            logger.warning(
                f"Failed to fetch primary TLS CA for Kafka {source_model.name}: {exc}"
            )
            return None

    async def deploy(self, model: KafkaPlatform):
        """Deploy Kafka cluster, preparing cross-cluster namespace for Cilium shadow Services."""
        if (
            model.is_replica
            and model.replica_source_id
            and not model.replica_source_bootstrap
        ):
            source_model = await self.get(model.replica_source_id)
            if await self._is_cross_cluster_pair(source_model, model):
                source_ns = await self._resolve_namespace(source_model)
                replica_ns = await self._resolve_namespace(model)
                if source_ns != replica_ns:
                    replica_kc = await self.kubeconfig(model)
                    await self._ensure_namespace(replica_kc, source_ns)
        await super().deploy(model)

    async def create_replica(
        self,
        source_model: KafkaPlatform,
        *,
        target_name: str,
        target_title: str | None = None,
        target_project_id: int | None = None,
        replication_policy: str = "identity",
        replica_source_bootstrap: str | None = None,
        topics_pattern: str | None = None,
        topics_exclude_pattern: str | None = None,
        groups_pattern: str | None = None,
        groups_exclude_pattern: str | None = None,
        sync_group_offsets: bool = True,
        mm2_replicas: int = 1,
        replica_count: int | None = None,
        storage_size: str | None = None,
        deploy: bool = True,
    ) -> KafkaPlatform:
        """Provision a new KafkaPlatform DR replica tracking an existing primary cluster."""
        if source_model.is_replica:
            raise ValueError(
                "Cannot create a DR replica from another DR replica; select a primary cluster."
            )
        clean_target_name = target_name.strip()
        if not clean_target_name:
            raise ValueError("Target cluster name is required.")
        if len(clean_target_name) > 32:
            raise ValueError("Target cluster name cannot be longer than 32 characters.")

        replica_cluster = KafkaPlatform(
            project_id=target_project_id or source_model.project_id,
            name=clean_target_name,
            title=target_title
            or f"{source_model.title or source_model.name} (DR Replica)",
            description=f"DR replica of {source_model.name} (MirrorMaker 2, {replication_policy})",
            replica_count=replica_count or source_model.replica_count,
            storage_size=storage_size or source_model.storage_size,
            cpu_request=source_model.cpu_request,
            cpu_limit=source_model.cpu_limit,
            mem_request=source_model.mem_request,
            mem_limit=source_model.mem_limit,
            jvm_xms_gb=source_model.jvm_xms_gb,
            jvm_xmx_gb=source_model.jvm_xmx_gb,
            jvm_max_direct_memory_gb=source_model.jvm_max_direct_memory_gb,
            jvm_extra_opts=source_model.jvm_extra_opts,
            enable_loadbalancer=source_model.enable_loadbalancer,
            cluster_role=source_model.cluster_role,
            deployment_method=source_model.deployment_method,
            is_replica=True,
            replica_source_id=source_model.id,
            replication_policy=replication_policy,
            replica_source_bootstrap=replica_source_bootstrap or None,
            topics_pattern=topics_pattern or ".*",
            topics_exclude_pattern=topics_exclude_pattern or DEFAULT_TOPICS_EXCLUDE,
            groups_pattern=groups_pattern or ".*",
            groups_exclude_pattern=groups_exclude_pattern or DEFAULT_GROUPS_EXCLUDE,
            sync_group_offsets=sync_group_offsets,
            mm2_replicas=mm2_replicas,
        )

        created = await self.create(replica_cluster)
        if deploy:
            await self.deploy(created)
        return created

    async def _build_cluster_meta(
        self, cluster: KafkaPlatform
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
            "k8s_cluster_id": k8s.id
            if k8s
            else (project.k8s_cluster_id if project else None),
            "k8s_cluster_name": k8s.name if k8s else None,
            "k8s_cluster_title": k8s.title if k8s else None,
        }

    async def start_promote(
        self, model: KafkaPlatform, *, reconfigure_source_as_replica: bool = True
    ) -> dict[str, Any]:
        """Enqueue a multi-step background Kafka DR failover/promotion workflow."""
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
                KafkaPlatform, model.replica_source_id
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
            replication_policy=model.replication_policy or "identity",
            reconfigure_source_as_replica=reconfigure_source_as_replica,
            initial_message="Queued",
        )
        run = await create_task_run(
            self.session,
            task_type="kafka_failover",
            resource_type="kafka",
            resource_id=model.id,
            related_resource_type="kafka" if model.replica_source_id else None,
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
            "citadel.tasks.kafka_dr_tasks.execute_kafka_dr_task",
            args=[platform_id],
        )
        return dr_state

    async def resume_dr(self, model: KafkaPlatform) -> dict[str, Any]:
        """Resume an interrupted or failed Kafka DR promote workflow."""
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
            "citadel.tasks.kafka_dr_tasks.execute_kafka_dr_task",
            args=[platform_id],
        )
        return dr_state

    async def get_replication_status(self, model: KafkaPlatform) -> dict[str, Any]:
        """Inspect live Strimzi MirrorMaker 2 CR and per-topic message lag for a DR replica."""
        if not model.is_replica:
            raise ValueError(f"Cluster '{model.name}' is not a DR replica.")

        replica_kubeconfig = await self.kubeconfig(model)
        replica_ns = await self._resolve_namespace(model)

        source_model: KafkaPlatform | None = None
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
        resolved_source_bootstrap = model.replica_source_bootstrap
        if source_model and source_ns:
            is_cross_cluster = await self._is_cross_cluster_pair(source_model, model)
            if not resolved_source_bootstrap:
                if is_cross_cluster:
                    resolved_source_bootstrap = (
                        f"{source_model.name}-kafka-repl-bootstrap.{source_ns}.svc.cluster.local:9095"
                    )
                else:
                    resolved_source_bootstrap = (
                        f"{source_model.name}-kafka-bootstrap.{source_ns}.svc.cluster.local:9093"
                    )

        def _collect() -> dict[str, Any]:
            replica_client = self._build_k8s_client(replica_kubeconfig)
            replica_custom = client.CustomObjectsApi(replica_client)
            replica_core = client.CoreV1Api(replica_client)

            mm2_info = _inspect_mm2_cr(
                replica_custom, replica_ns, f"{model.name}-mm2"
            )
            target_pod, target_ready_brokers = _find_ready_broker_pod(
                replica_core, replica_ns, model.name
            )
            target_offsets: dict[str, int] = {}
            if target_pod:
                try:
                    target_offsets = _exec_kafka_offsets(
                        replica_core, replica_ns, target_pod
                    )
                except Exception as exc:
                    logger.debug(
                        f"Could not fetch target offsets for {model.name}: {exc}"
                    )

            source_reachable = False
            source_ready_brokers = 0
            source_offsets: dict[str, int] = {}
            source_offsets_ok = False
            source_offsets_error: str | None = None
            if source_model and source_ns:
                try:
                    source_client = self._build_k8s_client(source_kubeconfig)
                    source_core = client.CoreV1Api(source_client)
                    src_pod, source_ready_brokers = _find_ready_broker_pod(
                        source_core, source_ns, source_model.name
                    )
                    if src_pod:
                        source_reachable = True
                        try:
                            source_offsets = _exec_kafka_offsets(
                                source_core, source_ns, src_pod
                            )
                            source_offsets_ok = True
                        except Exception as exc:
                            source_offsets_error = str(exc)
                            logger.debug(
                                f"Could not fetch source offsets for {source_model.name}: {exc}"
                            )
                except Exception as exc:
                    logger.debug(
                        f"Source cluster {source_model.name} unreachable: {exc}"
                    )

            policy = model.replication_policy or "identity"
            src_alias = source_model.name if source_model else ""
            per_topic_lag: list[dict[str, Any]] = []
            total_lag_messages: int | None = None
            source_user_topics_count: int | None = None

            if source_offsets_ok:
                total_lag_messages = 0
                source_user_topics = [
                    (topic, off)
                    for topic, off in source_offsets.items()
                    if not _is_internal_topic(topic)
                ]
                source_user_topics_count = len(source_user_topics)
                for topic, src_off in source_user_topics:
                    target_topic = (
                        f"{src_alias}.{topic}"
                        if policy == "default" and src_alias
                        else topic
                    )
                    tgt_off = target_offsets.get(target_topic, 0)
                    lag = max(0, src_off - tgt_off)
                    total_lag_messages += lag
                    per_topic_lag.append(
                        {
                            "topic": topic,
                            "target_topic": target_topic,
                            "source_offset": src_off,
                            "target_offset": tgt_off,
                            "lag": lag,
                        }
                    )
                per_topic_lag.sort(key=lambda item: (-item["lag"], item["topic"]))
                per_topic_lag = per_topic_lag[:50]

            sync_state, sync_message = _compute_sync_state(
                mm2_info=mm2_info,
                source_reachable=source_reachable,
                target_ready_brokers=target_ready_brokers,
                total_lag_messages=total_lag_messages,
                source_user_topics_count=source_user_topics_count,
                source_offsets_error=source_offsets_error,
            )

            return {
                "is_replica": True,
                "replication_policy": policy,
                "is_cross_cluster": is_cross_cluster,
                "replica_source_bootstrap": resolved_source_bootstrap,
                "sync_group_offsets": bool(model.sync_group_offsets),
                "sync_state": sync_state,
                "sync_message": sync_message,
                "total_lag_messages": total_lag_messages,
                "replicated_topics_count": len(
                    [t for t in target_offsets if not _is_internal_topic(t)]
                ),
                "per_topic_lag": per_topic_lag,
                "checked_at": ts_now().isoformat(),
                "mm2": mm2_info,
                "replica": {
                    "name": model.name,
                    "ready_brokers": target_ready_brokers,
                    "replica_count": model.replica_count,
                },
                "source": {
                    "id": model.replica_source_id,
                    "name": source_model.name if source_model else None,
                    "title": (source_model.title or source_model.name)
                    if source_model
                    else None,
                    "reachable": source_reachable,
                    "ready_brokers": source_ready_brokers,
                    "replica_count": source_model.replica_count if source_model else None,
                },
            }

        result = await asyncio.to_thread(_collect)
        state = await self.platform_state(model)
        if state is not None:
            extra = deepcopy(state.extra_data or {})
            extra["replication_status"] = result
            state.extra_data = extra
            flag_modified(state, "extra_data")
            await self.session.flush()
        return result

    async def restart_service(self, model: KafkaPlatform) -> dict:
        """Trigger a rolling restart of StrimziPodSets and Kafka Deployments."""
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            apps_api = client.AppsV1Api(k8s_client)
            restarted: list[str] = []

            try:
                pod_sets = custom_api.list_namespaced_custom_object(
                    group="core.strimzi.io",
                    version="v1beta2",
                    namespace=namespace,
                    plural="strimzipodsets",
                    label_selector=f"strimzi.io/cluster={model.name}",
                )
                for pod_set in pod_sets.get("items") or []:
                    ps_name = (pod_set.get("metadata") or {}).get("name")
                    if not ps_name:
                        continue
                    custom_api.patch_namespaced_custom_object(
                        group="core.strimzi.io",
                        version="v1beta2",
                        namespace=namespace,
                        plural="strimzipodsets",
                        name=ps_name,
                        body={
                            "metadata": {
                                "annotations": {
                                    "strimzi.io/manual-rolling-update": "true"
                                }
                            }
                        },
                    )
                    restarted.append(f"StrimziPodSet/{ps_name}")

                deployments = apps_api.list_namespaced_deployment(
                    namespace=namespace,
                    label_selector=f"strimzi.io/cluster={model.name}",
                )
                for dep in deployments.items:
                    if dep.metadata and dep.metadata.name:
                        self._patch_workload_restarted_at(
                            apps_api,
                            namespace,
                            "Deployment",
                            dep.metadata.name,
                            restarted_at,
                        )
                        restarted.append(f"Deployment/{dep.metadata.name}")
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart Kafka cluster {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")

            if not restarted:
                raise RuntimeError(
                    f"No restartable workloads found for {model.name} in namespace {namespace}"
                )

            logger.info(f"Triggered rolling restart for {model.name}: {restarted}")
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)

    async def overview_spec(self, model: KafkaPlatform) -> ServiceOverviewSpec:
        """Return Strimzi operator selectors for Kafka overview (including MM2 pods)."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"strimzi.io/cluster={model.name}",
                f"strimzi.io/cluster={model.name}-mm2",
                f"app.kubernetes.io/instance={model.name}",
            ],
            service_label_selectors=[f"strimzi.io/cluster={model.name}"],
            pvc_label_selectors=[f"strimzi.io/cluster={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )


# Register the poller class
from .poller import KafkaPoller  # noqa: E402, F401
