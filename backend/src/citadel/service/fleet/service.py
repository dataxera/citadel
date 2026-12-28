# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import json
import logging
from typing import Any, Optional

import redis.asyncio as aioredis
from fastapi import HTTPException, Request
from kubernetes import client
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.config import get_current_version, settings
from citadel.fw.argocd_drift import extract_argo_app_sources, has_argo_source_drift
from citadel.fw.auth.service import get_current_user
from citadel.fw.auth.license_crypto import LicenseValidationError, verify_license_document
from citadel.fw.permission import has_permission
from citadel.service.project.k8s import render_project_integration_manifest
from citadel.service.system_license.model import EnterpriseLicense
from citadel.service.system_license.views import (
    compute_cluster_compliance,
    get_or_create_installation_id,
)
from citadel.service.system_update.checker import get_cached_release_check
from citadel.service.system_update.model import SystemUpdateConfig
from citadel.service.system_update.semver import parse_semver
from citadel.service.k8s_cluster.permission import View as K8sClusterView
from citadel.service.project.permission import View as ProjectView
from citadel.service.stack.model import Stack
from citadel.fw.k8s_metrics import (
    find_alertmanager_service,
    find_prometheus_service,
    proxy_json_get,
)
from citadel.platform_service.airflow.model import (
    AirflowPlatform,
    AirflowPlatformState,
)
from citadel.platform_service.custom_app.model import (
    CustomAppPlatform,
    CustomAppPlatformState,
)
from citadel.platform_service.doris.model import DorisPlatform, DorisPlatformState
from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformState,
)
from citadel.platform_service.foundationdb.model import (
    FoundationDBPlatform,
    FoundationDBPlatformState,
)
from citadel.platform_service.hive_metastore.model import (
    HiveMetastorePlatform,
    HiveMetastorePlatformState,
)
from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.nifi.model import NifiPlatform, NifiPlatformState
from citadel.platform_service.overview import _build_k8s_client
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.superset.model import (
    SupersetPlatform,
    SupersetPlatformState,
)
from citadel.platform_service.trino.model import TrinoPlatform, TrinoPlatformState
from citadel.service.k8s_cluster.actions import get_cluster_integrations_for_stack
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterStatus
from citadel.service.project.model import Project
from citadel.tasks.poll_coordinator import schedule_k8s_cluster_poll

logger = logging.getLogger(__name__)

ALERT_CACHE_TTL_SECONDS = 15

CORE_INTEGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("argocd", "ArgoCD", "argocd_installed"),
    ("cert_manager", "Cert Manager", "cert_manager_installed"),
    ("cnpg", "CNPG Operator", "cnpg_installed"),
    ("envoy_gateway", "Envoy Gateway", "envoy_gateway_installed"),
    ("kafka_operator", "Kafka Operator", "kafka_operator_installed"),
    ("nifikop", "NiFi Operator", "nifikop_installed"),
    ("doris_operator", "Doris Operator", "doris_operator_installed"),
    ("fdb_operator", "FoundationDB Operator", "fdb_operator_installed"),
    ("kube_prometheus_stack", "Kube Prometheus Stack", "kube_prometheus_stack_installed"),
)

PLATFORM_REGISTRY: tuple[dict[str, Any], ...] = (
    {
        "key": "pgsql",
        "label": "CloudNative PG",
        "route": "/platform/pgsql",
        "model": PgSqlPlatform,
        "state_model": PgSqlPlatformState,
    },
    {
        "key": "doris",
        "label": "Apache Doris",
        "route": "/platform/doris",
        "model": DorisPlatform,
        "state_model": DorisPlatformState,
    },
    {
        "key": "doris_disaggregated",
        "label": "Apache Doris (Disaggregated)",
        "route": "/platform/doris-disaggregated",
        "model": DorisDisaggregatedPlatform,
        "state_model": DorisDisaggregatedPlatformState,
    },
    {
        "key": "foundationdb",
        "label": "FoundationDB",
        "route": "/platform/foundationdb",
        "model": FoundationDBPlatform,
        "state_model": FoundationDBPlatformState,
    },
    {
        "key": "hms",
        "label": "Hive Metastore",
        "route": "/platform/hive-metastore",
        "model": HiveMetastorePlatform,
        "state_model": HiveMetastorePlatformState,
    },
    {
        "key": "kafka",
        "label": "Apache Kafka",
        "route": "/platform/kafka",
        "model": KafkaPlatform,
        "state_model": KafkaPlatformState,
    },
    {
        "key": "trino",
        "label": "Trino Cluster",
        "route": "/platform/trino",
        "model": TrinoPlatform,
        "state_model": TrinoPlatformState,
    },
    {
        "key": "airflow",
        "label": "Apache Airflow",
        "route": "/platform/airflow",
        "model": AirflowPlatform,
        "state_model": AirflowPlatformState,
    },
    {
        "key": "nifi",
        "label": "Apache NiFi",
        "route": "/platform/nifi",
        "model": NifiPlatform,
        "state_model": NifiPlatformState,
    },
    {
        "key": "superset",
        "label": "Apache Superset",
        "route": "/platform/superset",
        "model": SupersetPlatform,
        "state_model": SupersetPlatformState,
    },
    {
        "key": "custom_app",
        "label": "Custom Apps",
        "route": "/platform/custom-app",
        "model": CustomAppPlatform,
        "state_model": CustomAppPlatformState,
    },
)


def _evaluate_cluster_sync(
    status_model: Optional[K8sClusterStatus],
    stack: Any | None = None,
) -> dict[str, Any]:
    """Evaluate core integration readiness and sync status for a cluster."""
    if not status_model or status_model.status != "online":
        return {
            "needs_sync": False,
            "sync_in_progress": False,
            "missing_or_errored": [],
        }

    sync_state = status_model.sync_state or {}
    if sync_state.get("status") == "in_progress":
        return {
            "needs_sync": False,
            "sync_in_progress": True,
            "missing_or_errored": [],
        }

    active_integrations = get_cluster_integrations_for_stack(stack)
    integrations_status = status_model.integrations_status or {}
    missing_or_errored: list[str] = []
    for key, label, installed_field in active_integrations:
        info = integrations_status.get(key) or {}
        st = info.get("status")
        if info.get("drifted") or st == "outdated":
            missing_or_errored.append(label)
            continue
        if st in ("pending", "online"):
            continue
        installed = bool(getattr(status_model, installed_field, False))
        if not installed or st in ("offline", "error"):
            missing_or_errored.append(label)

    has_sync_error = sync_state.get("status") in ("completed_with_errors", "error")
    return {
        "needs_sync": bool(missing_or_errored or has_sync_error),
        "sync_in_progress": False,
        "missing_or_errored": missing_or_errored,
    }


def _summarize_pvs(status_model: Optional[K8sClusterStatus]) -> dict[str, Any]:
    """Summarize PersistentVolume count, bound count, and GiB capacity/usage."""
    pvs = (status_model.pvs_details or []) if status_model else []
    pv_count = len(pvs)
    pv_bound = sum(1 for pv in pvs if pv.get("status") == "Bound")
    total_gib = sum(float(pv.get("capacity_gib") or 0.0) for pv in pvs)
    used_vals = [float(pv["used_gib"]) for pv in pvs if pv.get("used_gib") is not None]
    return {
        "pv_count": pv_count,
        "pv_bound": pv_bound,
        "storage_total_gib": round(total_gib, 2),
        "storage_used_gib": round(sum(used_vals), 2) if used_vals else None,
    }


def _evaluate_nodes(status_model: Optional[K8sClusterStatus]) -> tuple[int, int, list[dict[str, Any]]]:
    """Return (ready_nodes, total_nodes, unhealthy_nodes) from K8sClusterStatus."""
    if not status_model:
        return 0, 0, []

    details = status_model.nodes_details or []
    if details:
        ready = 0
        unhealthy: list[dict[str, Any]] = []
        for node in details:
            node_status = node.get("status", "Unknown")
            conditions = node.get("conditions") or []
            active_pressures = [
                c.get("type")
                for c in conditions
                if c.get("status") == "True"
                and c.get("type") in ("MemoryPressure", "DiskPressure", "PIDPressure", "NetworkUnavailable")
            ]
            if node_status == "Ready" and not active_pressures:
                ready += 1
            else:
                reason_parts = []
                if node_status != "Ready":
                    reason_parts.append(f"Status: {node_status}")
                if active_pressures:
                    reason_parts.append(", ".join(active_pressures))
                unhealthy.append(
                    {
                        "name": node.get("name", "unknown"),
                        "status": node_status,
                        "reason": "; ".join(reason_parts) or "Unhealthy",
                    }
                )
        return ready, len(details), unhealthy

    nodes_status = status_model.nodes_status or {}
    if nodes_status:
        ready = sum(1 for v in nodes_status.values() if v == "Ready")
        unhealthy = [
            {"name": k, "status": v, "reason": f"Status: {v}"}
            for k, v in nodes_status.items()
            if v != "Ready"
        ]
        return ready, len(nodes_status), unhealthy

    total = status_model.node_count or 0
    ready = total if status_model.status == "online" else 0
    return ready, total, []


def fetch_cluster_alerts(cluster: K8sCluster) -> tuple[list[dict[str, Any]], bool]:
    """Synchronously fetch active alerts from Alertmanager or Prometheus on a cluster."""
    k8s_client = _build_k8s_client(cluster)
    core_v1 = client.CoreV1Api(k8s_client)

    am_info = find_alertmanager_service(core_v1)
    if am_info:
        am_ns, am_svc, am_port = am_info
        try:
            raw_alerts = proxy_json_get(
                k8s_client, am_ns, am_svc, am_port, "/api/v2/alerts"
            )
            alerts: list[dict[str, Any]] = []
            for item in raw_alerts if isinstance(raw_alerts, list) else []:
                status_obj = item.get("status") or {}
                if status_obj.get("state") == "suppressed":
                    continue
                labels = item.get("labels") or {}
                annotations = item.get("annotations") or {}
                alerts.append(
                    {
                        "name": labels.get("alertname", "Alert"),
                        "severity": (labels.get("severity") or "warning").lower(),
                        "state": status_obj.get("state", "active"),
                        "summary": annotations.get("summary")
                        or annotations.get("message")
                        or annotations.get("description")
                        or "",
                        "description": annotations.get("description") or "",
                        "starts_at": item.get("startsAt"),
                        "namespace": labels.get("namespace") or "",
                        "labels": labels,
                        "source": "alertmanager",
                    }
                )
            return alerts, True
        except Exception as e:
            logger.debug(f"Alertmanager query failed for cluster {cluster.name}: {e}")

    prom_info = find_prometheus_service(core_v1)
    if prom_info:
        prom_ns, prom_svc, prom_port = prom_info
        try:
            payload = proxy_json_get(
                k8s_client, prom_ns, prom_svc, prom_port, "/api/v1/alerts"
            )
            raw_alerts = (
                (payload or {}).get("data", {}).get("alerts", [])
                if isinstance(payload, dict)
                else []
            )
            alerts = []
            for item in raw_alerts:
                if item.get("state") != "firing":
                    continue
                labels = item.get("labels") or {}
                annotations = item.get("annotations") or {}
                alerts.append(
                    {
                        "name": labels.get("alertname", "Alert"),
                        "severity": (labels.get("severity") or "warning").lower(),
                        "state": item.get("state", "firing"),
                        "summary": annotations.get("summary")
                        or annotations.get("message")
                        or annotations.get("description")
                        or "",
                        "description": annotations.get("description") or "",
                        "starts_at": item.get("activeAt"),
                        "namespace": labels.get("namespace") or "",
                        "labels": labels,
                        "source": "prometheus",
                    }
                )
            return alerts, True
        except Exception as e:
            logger.debug(f"Prometheus /api/v1/alerts failed for cluster {cluster.name}: {e}")

    return [], False


async def _get_cluster_alerts_cached(
    cluster: K8sCluster, bypass_cache: bool = False
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch cluster alerts with a short Redis cache to keep Fleet Overview snappy."""
    cache_key = f"mw:fleet:alerts:{cluster.id}"
    redis_client = None
    try:
        redis_client = aioredis.from_url(
            settings.celery_broker_url,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            decode_responses=True,
        )
        if not bypass_cache:
            cached = await redis_client.get(cache_key)
            if cached:
                parsed = json.loads(cached)
                return parsed.get("alerts", []), parsed.get("available", False)
    except Exception:
        redis_client = None

    try:
        alerts, available = await asyncio.to_thread(fetch_cluster_alerts, cluster)
    except Exception as e:
        logger.debug(f"Failed fetching alerts for cluster {cluster.id}: {e}")
        alerts, available = [], False

    if redis_client is not None:
        try:
            await redis_client.set(
                cache_key,
                json.dumps({"alerts": alerts, "available": available}),
                ex=ALERT_CACHE_TTL_SECONDS,
            )
        except Exception:
            pass
        finally:
            try:
                await redis_client.aclose()
            except Exception:
                pass

    return alerts, available


def fetch_cluster_argo_apps(cluster: K8sCluster) -> dict[str, dict[str, Any]]:
    """Synchronously fetch ArgoCD Applications in namespace 'argocd' for a cluster."""
    k8s_client = _build_k8s_client(cluster)
    custom_api = client.CustomObjectsApi(k8s_client)
    resp = custom_api.list_namespaced_custom_object(
        group="argoproj.io",
        version="v1alpha1",
        namespace="argocd",
        plural="applications",
    )
    apps: dict[str, dict[str, Any]] = {}
    for item in (resp or {}).get("items", []):
        name = (item.get("metadata") or {}).get("name")
        if name:
            apps[name] = item
    return apps


async def _get_cluster_argo_apps_cached(
    cluster: K8sCluster, bypass_cache: bool = False
) -> dict[str, dict[str, Any]]:
    """Fetch ArgoCD Applications for a cluster with a short Redis cache."""
    cache_key = f"mw:fleet:argo_apps:{cluster.id}"
    redis_client = None
    try:
        redis_client = aioredis.from_url(
            settings.celery_broker_url,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            decode_responses=True,
        )
        if not bypass_cache:
            cached = await redis_client.get(cache_key)
            if cached:
                parsed = json.loads(cached)
                if isinstance(parsed, dict):
                    return parsed
    except Exception:
        redis_client = None

    try:
        apps = await asyncio.to_thread(fetch_cluster_argo_apps, cluster)
    except Exception as e:
        logger.debug(f"Failed fetching ArgoCD apps for cluster {cluster.id}: {e}")
        apps = {}

    if redis_client is not None:
        try:
            await redis_client.set(
                cache_key,
                json.dumps(apps),
                ex=ALERT_CACHE_TTL_SECONDS,
            )
        except Exception:
            pass
        finally:
            try:
                await redis_client.aclose()
            except Exception:
                pass

    return apps


async def _get_accessible_projects(
    request: Request,
    session: AsyncSession,
    project_id: Optional[int],
    user: Optional[Any] = None,
) -> tuple[list[Project], Optional[Project]]:
    """Return accessible projects for the current user and optional target project."""
    all_projects = list((await session.exec(select(Project).order_by(Project.id.asc()))).all())

    if settings.enable_auth:
        if user is None:
            user = await get_current_user(request, session)
        if not user.is_superadmin:
            filtered_projects: list[Project] = []
            for p in all_projects:
                if await has_permission(
                    request, ProjectView, context=p, user=user, session=session
                ):
                    filtered_projects.append(p)
            all_projects = filtered_projects

    target_project: Optional[Project] = None
    if project_id is not None:
        target_project = next((p for p in all_projects if p.id == project_id), None)
        if target_project is None:
            raise HTTPException(status_code=404, detail="Project not found")

    return all_projects, target_project


async def collect_fleet_overview(
    request: Request,
    session: AsyncSession,
    *,
    project_id: Optional[int] = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Collect aggregated cluster health, capacity, alerts, platform status, and required actions."""
    user = await get_current_user(request, session) if settings.enable_auth else None
    accessible_projects, target_project = await _get_accessible_projects(
        request, session, project_id, user=user
    )
    scoped_projects = [target_project] if target_project else accessible_projects
    scoped_project_ids = {p.id for p in scoped_projects}
    project_by_id = {p.id: p for p in accessible_projects}

    # Clusters: all clusters if superadmin/auth-disabled, or clusters hosting accessible projects
    all_clusters = list((await session.exec(select(K8sCluster).order_by(K8sCluster.id.asc()))).all())
    if target_project:
        clusters = [c for c in all_clusters if c.id == target_project.k8s_cluster_id]
    elif user is not None and not user.is_superadmin:
        cluster_ids_from_projects = {p.k8s_cluster_id for p in accessible_projects}
        filtered_clusters: list[K8sCluster] = []
        for c in all_clusters:
            if c.id in cluster_ids_from_projects or await has_permission(
                request, K8sClusterView, context=c, user=user, session=session
            ):
                filtered_clusters.append(c)
        clusters = filtered_clusters
    else:
        clusters = all_clusters

    if refresh:
        for cluster in clusters:
            await schedule_k8s_cluster_poll(cluster.id)

    cluster_ids = [c.id for c in clusters]
    status_rows = (
        list(
            (
                await session.exec(
                    select(K8sClusterStatus).where(
                        K8sClusterStatus.k8s_cluster_id.in_(cluster_ids)
                    )
                )
            ).all()
        )
        if cluster_ids
        else []
    )
    status_by_cluster = {s.k8s_cluster_id: s for s in status_rows}

    stack_ids = list({c.stack_id for c in clusters if c.stack_id is not None})
    stack_rows = (
        list((await session.exec(select(Stack).where(Stack.id.in_(stack_ids)))).all())
        if stack_ids
        else []
    )
    stack_by_id = {s.id: s for s in stack_rows}

    actions_required: list[dict[str, Any]] = []
    cluster_summaries: list[dict[str, Any]] = []

    clusters_online = 0
    nodes_ready_total = 0
    nodes_total = 0
    cpu_total = 0.0
    cpu_allocated = 0.0
    ram_total = 0.0
    ram_allocated = 0.0

    projects_per_cluster: dict[int, int] = {}
    for proj in scoped_projects:
        if proj.k8s_cluster_id is not None:
            projects_per_cluster[proj.k8s_cluster_id] = (
                projects_per_cluster.get(proj.k8s_cluster_id, 0) + 1
            )

    # Alert fetching tasks for online clusters with prometheus stack
    alert_tasks = []
    alert_cluster_refs: list[K8sCluster] = []

    for cluster in clusters:
        st = status_by_cluster.get(cluster.id)
        c_status = st.status if st else "unknown"
        if c_status == "online":
            clusters_online += 1

        ready_nodes, total_nodes, unhealthy_nodes = _evaluate_nodes(st)
        nodes_ready_total += ready_nodes
        nodes_total += total_nodes

        c_cpu_tot = float(st.cpu_total) if st else 0.0
        c_cpu_alloc = float(st.cpu_allocated) if st else 0.0
        c_ram_tot = float(st.ram_total) if st else 0.0
        c_ram_alloc = float(st.ram_allocated) if st else 0.0
        cpu_total += c_cpu_tot
        cpu_allocated += c_cpu_alloc
        ram_total += c_ram_tot
        ram_allocated += c_ram_alloc

        stack = stack_by_id.get(cluster.stack_id) if cluster.stack_id else None
        active_integrations = get_cluster_integrations_for_stack(stack)
        sync_info = _evaluate_cluster_sync(st, stack=stack)
        k8s_ver = st.k8s_version if st else None
        stack_supported_versions = list(stack.supported_k8s_versions or []) if stack else []
        stack_k8s_compatible = (
            stack.is_k8s_version_compatible(k8s_ver) if stack else True
        )

        pv_summary = _summarize_pvs(st)
        integrations_installed = (
            sum(1 for _, _, field in active_integrations if getattr(st, field, False))
            if st
            else 0
        )

        cluster_summaries.append(
            {
                "id": cluster.id,
                "name": cluster.name,
                "title": cluster.title,
                "type": cluster.type,
                "environment": getattr(cluster, "environment", None),
                "status": c_status,
                "message": st.message if st else None,
                "k8s_version": k8s_ver,
                "stack_name": (stack.title or stack.name) if stack else None,
                "stack_k8s_compatible": stack_k8s_compatible,
                "stack_supported_k8s_versions": stack_supported_versions,
                "ready_nodes": ready_nodes,
                "total_nodes": total_nodes,
                "unhealthy_nodes": unhealthy_nodes,
                "cpu_total": round(c_cpu_tot, 2),
                "cpu_allocated": round(c_cpu_alloc, 2),
                "ram_total": round(c_ram_tot, 2),
                "ram_allocated": round(c_ram_alloc, 2),
                **pv_summary,
                "needs_sync": sync_info["needs_sync"],
                "sync_in_progress": sync_info["sync_in_progress"],
                "missing_integrations": sync_info["missing_or_errored"],
                "integrations_installed": integrations_installed,
                "integrations_total": len(active_integrations),
                "projects_count": projects_per_cluster.get(cluster.id, 0),
                "services_total": 0,
                "services_online": 0,
                "services_degraded": 0,
                "alerts_total": 0,
                "alerts_critical": 0,
                "alerts_warning": 0,
                "kube_prometheus_stack_installed": bool(
                    st and st.kube_prometheus_stack_installed
                ),
                "last_update": st.last_update.isoformat() if st and st.last_update else None,
            }
        )

        if stack and k8s_ver and not stack_k8s_compatible:
            actions_required.append(
                {
                    "id": f"cluster-stack-compat-{cluster.id}",
                    "severity": "warning",
                    "category": "stack_compatibility",
                    "title": (
                        f"Cluster '{cluster.title}' Kubernetes {k8s_ver} is incompatible "
                        f"with stack '{stack.title or stack.name}'"
                    ),
                    "detail": (
                        f"Assigned stack supports Kubernetes: "
                        f"{', '.join(stack_supported_versions)}"
                    ),
                    "target_route": f"/k8s_clusters/{cluster.id}",
                    "cluster_name": cluster.title,
                    "project_name": None,
                }
            )

        if c_status in ("offline", "error"):
            actions_required.append(
                {
                    "id": f"cluster-{cluster.id}",
                    "severity": "critical",
                    "category": "cluster",
                    "title": f"Cluster '{cluster.title}' is {c_status}",
                    "detail": (st.message if st and st.message else f"Kubernetes cluster is {c_status}"),
                    "target_route": f"/k8s_clusters/{cluster.id}",
                    "cluster_name": cluster.title,
                    "project_name": None,
                }
            )
        else:
            for u_node in unhealthy_nodes:
                actions_required.append(
                    {
                        "id": f"node-{cluster.id}-{u_node['name']}",
                        "severity": "critical",
                        "category": "node",
                        "title": f"Node '{u_node['name']}' unhealthy",
                        "detail": f"{cluster.title}: {u_node['reason']}",
                        "target_route": f"/k8s_clusters/{cluster.id}",
                        "cluster_name": cluster.title,
                        "project_name": None,
                    }
                )

            if sync_info["needs_sync"]:
                missing_list = ", ".join(sync_info["missing_or_errored"][:3])
                more_count = max(0, len(sync_info["missing_or_errored"]) - 3)
                detail = (
                    f"Outdated, missing, or errored integrations: {missing_list}"
                    + (f" (+{more_count} more)" if more_count else "")
                    if missing_list
                    else "Cluster integration sync completed with errors"
                )
                actions_required.append(
                    {
                        "id": f"cluster-sync-{cluster.id}",
                        "severity": "warning",
                        "category": "integration_sync",
                        "title": f"Cluster '{cluster.title}' integrations require sync",
                        "detail": detail,
                        "target_route": f"/k8s_clusters/{cluster.id}",
                        "cluster_name": cluster.title,
                        "project_name": None,
                    }
                )

        if c_status == "online" and st and st.kube_prometheus_stack_installed:
            alert_cluster_refs.append(cluster)
            alert_tasks.append(_get_cluster_alerts_cached(cluster, bypass_cache=refresh))

    # Gather alerts concurrently across clusters
    cluster_summary_by_id = {c["id"]: c for c in cluster_summaries}
    all_alerts: list[dict[str, Any]] = []
    alertmanager_available = False
    if alert_tasks:
        results = await asyncio.gather(*alert_tasks, return_exceptions=True)
        for cluster, res in zip(alert_cluster_refs, results):
            if isinstance(res, Exception):
                continue
            c_alerts, c_avail = res
            if c_avail:
                alertmanager_available = True
            c_summary = cluster_summary_by_id.get(cluster.id)
            for alert in c_alerts:
                enriched = {
                    **alert,
                    "cluster_id": cluster.id,
                    "cluster_name": cluster.title,
                }
                all_alerts.append(enriched)
                if c_summary is not None:
                    c_summary["alerts_total"] += 1
                    if enriched["severity"] == "critical":
                        c_summary["alerts_critical"] += 1
                    elif enriched["severity"] == "warning":
                        c_summary["alerts_warning"] += 1
                if enriched["severity"] == "critical":
                    actions_required.append(
                        {
                            "id": f"alert-{cluster.id}-{enriched['name']}-{enriched.get('namespace', '')}",
                            "severity": "critical",
                            "category": "alert",
                            "title": f"Alert: {enriched['name']}",
                            "detail": enriched.get("summary") or f"Firing in {cluster.title} ({enriched.get('namespace') or 'cluster-wide'})",
                            "target_route": f"/k8s_clusters/{cluster.id}",
                            "cluster_name": cluster.title,
                            "project_name": None,
                        }
                    )

    # Check project sync status
    clusters_by_id = {c.id: c for c in clusters}
    completed_cluster_ids = {
        proj.k8s_cluster_id
        for proj in scoped_projects
        if (proj.sync_state or {}).get("status") == "completed"
        and status_by_cluster.get(proj.k8s_cluster_id)
        and status_by_cluster[proj.k8s_cluster_id].status == "online"
        and proj.k8s_cluster_id in clusters_by_id
    }
    argo_apps_by_cluster: dict[int, dict[str, dict[str, Any]]] = {}
    if completed_cluster_ids:
        target_clusters = [clusters_by_id[cid] for cid in completed_cluster_ids]
        argo_results = await asyncio.gather(
            *(
                _get_cluster_argo_apps_cached(c, bypass_cache=refresh)
                for c in target_clusters
            ),
            return_exceptions=True,
        )
        for c, res in zip(target_clusters, argo_results):
            if isinstance(res, dict):
                argo_apps_by_cluster[c.id] = res

    projects_needing_sync = 0
    for proj in scoped_projects:
        p_sync = (proj.sync_state or {}).get("status")
        cluster_st = status_by_cluster.get(proj.k8s_cluster_id)
        cluster_online = bool(cluster_st and cluster_st.status == "online")
        if p_sync in ("error", "completed_with_errors"):
            projects_needing_sync += 1
            actions_required.append(
                {
                    "id": f"project-sync-{proj.id}",
                    "severity": "warning",
                    "category": "integration_sync",
                    "title": f"Project '{proj.title}' integration sync failed",
                    "detail": (proj.sync_state or {}).get("error") or "One or more project integrations failed to sync",
                    "target_route": f"/projects/{proj.id}",
                    "cluster_name": None,
                    "project_name": proj.title,
                }
            )
        elif cluster_online and p_sync in (None, "stale"):
            projects_needing_sync += 1
            actions_required.append(
                {
                    "id": f"project-sync-{proj.id}",
                    "severity": "warning",
                    "category": "integration_sync",
                    "title": f"Project '{proj.title}' integrations require sync",
                    "detail": "Project integrations have not been synced yet"
                    if p_sync is None
                    else "Project integrations are out of date",
                    "target_route": f"/projects/{proj.id}",
                    "cluster_name": None,
                    "project_name": proj.title,
                }
            )
        elif cluster_online and p_sync == "completed":
            argo_apps = argo_apps_by_cluster.get(proj.k8s_cluster_id)
            if argo_apps:
                app_name = f"{proj.name}-citadel-project-integrations"
                live_app = argo_apps.get(app_name)
                if live_app is not None:
                    try:
                        manifest, _ = await render_project_integration_manifest(
                            session, proj, "citadel_project_integrations"
                        )
                        expected_source = extract_argo_app_sources(manifest).get(app_name)
                        if has_argo_source_drift(expected_source, live_app):
                            projects_needing_sync += 1
                            actions_required.append(
                                {
                                    "id": f"project-sync-{proj.id}",
                                    "severity": "warning",
                                    "category": "integration_sync",
                                    "title": f"Project '{proj.title}' integrations require sync",
                                    "detail": "Project integrations are out of date",
                                    "target_route": f"/projects/{proj.id}",
                                    "cluster_name": None,
                                    "project_name": proj.title,
                                }
                            )
                    except Exception as e:
                        logger.debug(
                            f"Could not check integration drift for project {proj.name}: {e}"
                        )

    # Platform services health matrix
    platform_summaries: list[dict[str, Any]] = []
    services_total = 0
    services_online = 0
    services_pending = 0
    services_error = 0
    services_offline = 0
    services_decommissioned = 0

    for entry in PLATFORM_REGISTRY:
        if (
            entry["key"] in ("foundationdb", "doris_disaggregated")
            and not settings.enable_doris_disaggregated
        ):
            continue
        model_cls = entry["model"]
        state_cls = entry["state_model"]

        stmt = select(model_cls)
        if scoped_project_ids:
            stmt = stmt.where(model_cls.project_id.in_(scoped_project_ids))
        elif target_project is not None or settings.enable_auth:
            # No accessible projects -> empty
            instances = []
        else:
            instances = list((await session.exec(stmt)).all())

        if scoped_project_ids:
            instances = list((await session.exec(stmt)).all())

        inst_ids = [inst.id for inst in instances]
        states_by_pid: dict[int, Any] = {}
        if inst_ids:
            state_rows = (
                await session.exec(
                    select(state_cls).where(state_cls.platform_id.in_(inst_ids))
                )
            ).all()
            states_by_pid = {s.platform_id: s for s in state_rows}

        counts = {"online": 0, "pending": 0, "error": 0, "offline": 0}
        decommissioned_count = 0
        unhealthy_list: list[dict[str, Any]] = []

        for inst in instances:
            st_obj = states_by_pid.get(inst.id)
            if st_obj is not None and st_obj.active is False:
                decommissioned_count += 1
                continue
            st_val = st_obj.status if st_obj else "pending"
            if st_val not in counts:
                st_val = "pending"
            counts[st_val] += 1

            proj = project_by_id.get(inst.project_id)
            if proj and proj.k8s_cluster_id in cluster_summary_by_id:
                c_sum = cluster_summary_by_id[proj.k8s_cluster_id]
                c_sum["services_total"] += 1
                if st_val == "online":
                    c_sum["services_online"] += 1
                else:
                    c_sum["services_degraded"] += 1

            if st_val in ("error", "offline", "pending"):
                proj_title = proj.title if proj else f"Project #{inst.project_id}"
                inst_label = getattr(inst, "title", None) or inst.name
                unhealthy_list.append(
                    {
                        "id": inst.id,
                        "name": inst.name,
                        "title": inst_label,
                        "status": st_val,
                        "message": st_obj.message if st_obj else None,
                        "project_id": inst.project_id,
                        "project_name": proj_title,
                        "route": f"{entry['route']}/{inst.id}",
                    }
                )
                actions_required.append(
                    {
                        "id": f"svc-{entry['key']}-{inst.id}",
                        "severity": "critical" if st_val in ("error", "offline") else "warning",
                        "category": "platform_service",
                        "title": f"{entry['label']} '{inst_label}' is {st_val}",
                        "detail": (st_obj.message if st_obj and st_obj.message else f"Project: {proj_title}"),
                        "target_route": f"{entry['route']}/{inst.id}",
                        "cluster_name": None,
                        "project_name": proj_title,
                    }
                )

        type_total = sum(counts.values())
        services_total += type_total
        services_online += counts["online"]
        services_pending += counts["pending"]
        services_error += counts["error"]
        services_offline += counts["offline"]
        services_decommissioned += decommissioned_count

        platform_summaries.append(
            {
                "key": entry["key"],
                "label": entry["label"],
                "route": entry["route"],
                "total": type_total,
                "online": counts["online"],
                "pending": counts["pending"],
                "error": counts["error"],
                "offline": counts["offline"],
                "decommissioned": decommissioned_count,
                "unhealthy_instances": unhealthy_list,
            }
        )

    # Enterprise license expiration / validity & cluster compliance alerts (for superadmins or auth-disabled)
    if not settings.enable_auth or (user is not None and user.is_superadmin):
        lic_stmt = (
            select(EnterpriseLicense)
            .where(EnterpriseLicense.is_active == True)  # noqa: E712
            .order_by(EnterpriseLicense.id.desc())
        )
        lic_records = (await session.exec(lic_stmt)).all()
        if lic_records:
            inst_id = await get_or_create_installation_id(session)
            verified_licenses = []
            for lic_record in lic_records:
                try:
                    verified_lic = verify_license_document(
                        lic_record.raw_license,
                        expected_installation_id=inst_id,
                    )
                    verified_licenses.append(verified_lic)
                    if verified_lic.status == "expiring_soon":
                        actions_required.append(
                            {
                                "id": f"enterprise-license-{lic_record.id}",
                                "severity": "warning",
                                "category": "license",
                                "title": f"Enterprise License {verified_lic.license_id} expires in {verified_lic.days_remaining} day(s)",
                                "detail": (
                                    f"License {verified_lic.license_id} ({verified_lic.customer_name}) "
                                    f"expires on {verified_lic.expires_at.date().isoformat()}."
                                ),
                                "target_route": "/system/license",
                                "cluster_name": None,
                                "project_name": None,
                            }
                        )
                    elif verified_lic.status == "expired":
                        actions_required.append(
                            {
                                "id": f"enterprise-license-{lic_record.id}",
                                "severity": "critical",
                                "category": "license",
                                "title": f"Enterprise License {verified_lic.license_id} has expired",
                                "detail": (
                                    f"License {verified_lic.license_id} ({verified_lic.customer_name}) "
                                    f"expired on {verified_lic.expires_at.date().isoformat()}. Renew to avoid AGPLv3 fallback."
                                ),
                                "target_route": "/system/license",
                                "cluster_name": None,
                                "project_name": None,
                            }
                        )
                except LicenseValidationError as exc:
                    actions_required.append(
                        {
                            "id": f"enterprise-license-{lic_record.id}",
                            "severity": "critical",
                            "category": "license",
                            "title": f"Enterprise License {lic_record.license_id} is invalid",
                            "detail": str(exc),
                            "target_route": "/system/license",
                            "cluster_name": None,
                            "project_name": None,
                        }
                    )

            compliance_items = await compute_cluster_compliance(session, verified_licenses)
            for comp in compliance_items:
                if comp.compliance_status == "over_capacity":
                    actions_required.append(
                        {
                            "id": f"license-cluster-vcpu-{comp.id}",
                            "severity": "critical",
                            "category": "license",
                            "title": f"Cluster '{comp.title or comp.name}' exceeds licensed vCPU capacity",
                            "detail": f"{comp.cpu_total} vCPUs detected vs {comp.licensed_vcpu} vCPUs licensed.",
                            "target_route": "/system/license",
                            "cluster_name": comp.title or comp.name,
                            "project_name": None,
                        }
                    )
                elif comp.compliance_status == "environment_mismatch":
                    actions_required.append(
                        {
                            "id": f"license-cluster-env-{comp.id}",
                            "severity": "warning",
                            "category": "license",
                            "title": f"Cluster '{comp.title or comp.name}' environment mismatch",
                            "detail": f"Cluster is '{comp.environment}' but licensed for {', '.join(comp.licensed_environments)}.",
                            "target_route": "/system/license",
                            "cluster_name": comp.title or comp.name,
                            "project_name": None,
                        }
                    )
                elif comp.compliance_status == "unlicensed":
                    actions_required.append(
                        {
                            "id": f"license-cluster-unlicensed-{comp.id}",
                            "severity": "warning",
                            "category": "license",
                            "title": f"Cluster '{comp.title or comp.name}' has no enterprise license",
                            "detail": f"Cluster UID {comp.cluster_uid} is not covered by any active license.",
                            "target_route": "/system/license",
                            "cluster_name": comp.title or comp.name,
                            "project_name": None,
                        }
                    )

        # System update availability alert (from cached check, never blocks fleet overview)
        update_cfg = (await session.exec(select(SystemUpdateConfig).limit(1))).first()
        update_channel = update_cfg.channel if update_cfg is not None else settings.update_channel
        cached_update = await get_cached_release_check(channel=update_channel)
        if cached_update and cached_update.get("update_available"):
            latest_release = cached_update.get("latest_release") or {}
            latest_version = str(latest_release.get("version") or "").lstrip("v")
            current_version = get_current_version().lstrip("v")
            if latest_version:
                is_newer = True
                try:
                    is_newer = parse_semver(latest_version) > parse_semver(current_version)
                except ValueError:
                    is_newer = latest_version != current_version
                if is_newer:
                    actions_required.append(
                        {
                            "id": f"system-update-{latest_version}",
                            "severity": "warning",
                            "category": "system_update",
                            "title": f"Citadel update available: v{latest_version}",
                            "detail": (
                                f"A newer Citadel release (v{latest_version}) is available "
                                f"(currently running v{current_version})."
                            ),
                            "target_route": "/system/updates",
                            "cluster_name": None,
                            "project_name": None,
                        }
                    )

    # Sort actions: critical first, then warning
    severity_rank = {"critical": 0, "warning": 1}
    actions_required.sort(key=lambda item: (severity_rank.get(item["severity"], 2), item["title"]))

    alerts_critical = sum(1 for a in all_alerts if a.get("severity") == "critical")
    alerts_warning = sum(1 for a in all_alerts if a.get("severity") != "critical")

    has_critical = any(a["severity"] == "critical" for a in actions_required)
    has_warning = any(a["severity"] == "warning" for a in actions_required)
    overall_health = "critical" if has_critical else ("degraded" if has_warning else "healthy")

    return {
        "summary": {
            "health": overall_health,
            "clusters_online": clusters_online,
            "clusters_total": len(clusters),
            "nodes_ready": nodes_ready_total,
            "nodes_total": nodes_total,
            "cpu_total": round(cpu_total, 2),
            "cpu_allocated": round(cpu_allocated, 2),
            "ram_total": round(ram_total, 2),
            "ram_allocated": round(ram_allocated, 2),
            "alerts_critical": alerts_critical,
            "alerts_warning": alerts_warning,
            "alerts_total": len(all_alerts),
            "alertmanager_available": alertmanager_available,
            "services_total": services_total,
            "services_online": services_online,
            "services_pending": services_pending,
            "services_error": services_error,
            "services_offline": services_offline,
            "services_decommissioned": services_decommissioned,
            "projects_total": len(scoped_projects),
            "projects_needing_sync": projects_needing_sync,
            "actions_required_count": len(actions_required),
        },
        "actions_required": actions_required,
        "clusters": cluster_summaries,
        "alerts": sorted(
            all_alerts,
            key=lambda a: (0 if a.get("severity") == "critical" else 1, a.get("name", "")),
        ),
        "platforms": platform_summaries,
    }
