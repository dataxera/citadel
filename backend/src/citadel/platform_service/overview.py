# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import json
import logging
import tempfile
import time
from typing import Any

from kubernetes import client, config
from pydantic import BaseModel, Field

from citadel.fw.k8s_metrics import (
    find_alertmanager_service,
    find_prometheus_service,
    proxy_json_get,
    query_metrics_api_pod_usage,
    query_prometheus_pod_usage,
    query_prometheus_volume_stats,
)
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.k8s_cluster.service import (
    build_pvc_node_map,
    build_pvc_pod_map,
    build_pvcs_details,
    build_pvs_details,
    parse_k8s_bytes_to_gib,
    parse_k8s_cpu,
)
from citadel.service.project.probe_client import ProbeClientError, probe_tcp
from citadel.tasks.poll_coordinator import _get_redis_client

logger = logging.getLogger(__name__)

OVERVIEW_CACHE_TTL_SECONDS = 5
_memory_overview_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class ServiceOverviewSpec(BaseModel):
    """Specification describing how to discover Kubernetes resources for a platform service."""

    pod_label_selectors: list[str] = Field(default_factory=list)
    service_label_selectors: list[str] = Field(default_factory=list)
    service_names: list[str] = Field(default_factory=list)
    pvc_label_selectors: list[str] = Field(default_factory=list)
    pvc_names: list[str] = Field(default_factory=list)
    discover_from_argocd: bool = True
    alert_match_names: list[str] = Field(default_factory=list)


def _build_k8s_client(cluster: K8sCluster) -> client.ApiClient:
    """Construct a Kubernetes ApiClient from a K8sCluster record."""
    conf = client.Configuration()
    if cluster.type == K8sClusterType.IN_CLUSTER:
        config.load_incluster_config(client_configuration=conf)
    else:
        if not cluster.kubeconfig:
            raise RuntimeError(f"Cluster '{cluster.name}' has no kubeconfig")
        with tempfile.NamedTemporaryFile(mode="w") as kf:
            kf.write(cluster.kubeconfig)
            kf.flush()
            config.load_kube_config(config_file=kf.name, client_configuration=conf)
    conf.request_timeout = 10
    return client.ApiClient(conf)


def _discover_argocd_resources(
    custom_api: Any, app_name: str, namespace: str
) -> tuple[list[str], list[str]]:
    """Discover Service and PVC names managed by the ArgoCD Application."""
    service_names: list[str] = []
    pvc_names: list[str] = []
    try:
        app = custom_api.get_namespaced_custom_object(
            group="argoproj.io",
            version="v1alpha1",
            namespace="argocd",
            plural="applications",
            name=app_name,
        )
        for res in (app.get("status") or {}).get("resources") or []:
            kind = res.get("kind")
            res_name = res.get("name")
            res_ns = res.get("namespace") or namespace
            if not res_name or res_ns != namespace:
                continue
            if kind == "Service" and res_name not in service_names:
                service_names.append(res_name)
            elif kind == "PersistentVolumeClaim" and res_name not in pvc_names:
                pvc_names.append(res_name)
    except Exception as e:
        logger.debug(f"Could not discover ArgoCD resources for '{app_name}': {e}")
    return service_names, pvc_names


def _extract_pod_info(pod: Any) -> dict[str, Any]:
    """Normalize a Kubernetes Pod object into a summary dictionary."""
    meta = getattr(pod, "metadata", None)
    spec = getattr(pod, "spec", None)
    status = getattr(pod, "status", None)

    containers = getattr(spec, "containers", None) or []
    container_statuses = getattr(status, "container_statuses", None) or []
    total_containers = len(containers) or len(container_statuses)
    ready_containers = sum(1 for cs in container_statuses if getattr(cs, "ready", False))
    restarts = sum(int(getattr(cs, "restart_count", 0) or 0) for cs in container_statuses)

    phase = getattr(status, "phase", None) or "Unknown"
    if getattr(meta, "deletion_timestamp", None) is not None:
        phase = "Terminating"
    status_reason = phase
    for cs in container_statuses:
        state = getattr(cs, "state", None)
        waiting = getattr(state, "waiting", None)
        terminated = getattr(state, "terminated", None)
        if waiting and getattr(waiting, "reason", None):
            status_reason = waiting.reason
            break
        if terminated and getattr(terminated, "reason", None) and phase != "Running":
            status_reason = terminated.reason
            break

    cpu_req = 0.0
    cpu_lim = 0.0
    mem_req = 0.0
    mem_lim = 0.0
    for c in containers:
        res = getattr(c, "resources", None)
        reqs = getattr(res, "requests", None) or {}
        lims = getattr(res, "limits", None) or {}
        cpu_req += parse_k8s_cpu(reqs.get("cpu"))
        cpu_lim += parse_k8s_cpu(lims.get("cpu"))
        mem_req += parse_k8s_bytes_to_gib(reqs.get("memory"))
        mem_lim += parse_k8s_bytes_to_gib(lims.get("memory"))

    created_at = getattr(meta, "creation_timestamp", None)
    return {
        "name": getattr(meta, "name", "unknown"),
        "phase": phase,
        "status_reason": status_reason,
        "ready": f"{ready_containers}/{total_containers}",
        "ready_containers": ready_containers,
        "total_containers": total_containers,
        "restarts": restarts,
        "node_name": getattr(spec, "node_name", None),
        "pod_ip": getattr(status, "pod_ip", None),
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "cpu_requested_cores": round(cpu_req, 4),
        "cpu_limit_cores": round(cpu_lim, 4),
        "memory_requested_gib": round(mem_req, 4),
        "memory_limit_gib": round(mem_lim, 4),
    }


def _extract_service_info(svc: Any, namespace: str) -> dict[str, Any]:
    """Normalize a Kubernetes Service object into a summary dictionary."""
    meta = getattr(svc, "metadata", None)
    spec = getattr(svc, "spec", None)
    status = getattr(svc, "status", None)

    svc_name = getattr(meta, "name", "unknown")
    external_ips = list(getattr(spec, "external_i_ps", None) or [])
    lb = getattr(status, "load_balancer", None)
    for ing in getattr(lb, "ingress", None) or []:
        ip_or_host = getattr(ing, "ip", None) or getattr(ing, "hostname", None)
        if ip_or_host and ip_or_host not in external_ips:
            external_ips.append(ip_or_host)

    ports = []
    for p in getattr(spec, "ports", None) or []:
        target_port = getattr(p, "target_port", None)
        ports.append(
            {
                "name": getattr(p, "name", None) or str(getattr(p, "port", "")),
                "port": getattr(p, "port", None),
                "target_port": str(target_port) if target_port is not None else None,
                "protocol": getattr(p, "protocol", None) or "TCP",
                "probe": {"status": "unknown", "latency_ms": None, "message": None},
            }
        )

    return {
        "name": svc_name,
        "namespace": namespace,
        "type": getattr(spec, "type", None) or "ClusterIP",
        "cluster_ip": getattr(spec, "cluster_ip", None),
        "external_ips": external_ips,
        "ports": ports,
    }


def _alert_matches_service(
    labels: dict[str, Any], namespace: str, match_tokens: set[str]
) -> bool:
    """Return True if an alert's labels belong to this namespace and match the service."""
    alert_ns = labels.get("namespace") or labels.get("exported_namespace")
    if alert_ns != namespace:
        return False
    if not match_tokens:
        return True
    candidate_keys = (
        "pod",
        "exported_pod",
        "service",
        "persistentvolumeclaim",
        "cluster",
        "cnpg_cluster",
        "instance",
        "job",
        "app_kubernetes_io_instance",
    )
    for key in candidate_keys:
        val = labels.get(key)
        if not val:
            continue
        val_str = str(val)
        if val_str in match_tokens or any(tok in val_str for tok in match_tokens):
            return True
    return False


def _query_alerts(
    k8s_client: Any,
    core_v1: Any,
    prom_info: tuple[str, str, int] | None,
    namespace: str,
    match_tokens: set[str],
) -> tuple[list[dict[str, Any]], bool]:
    """Query Alertmanager (/api/v2/alerts) with fallback to Prometheus (/api/v1/alerts)."""
    am_info = find_alertmanager_service(core_v1)
    if am_info:
        am_ns, am_svc, am_port = am_info
        try:
            raw_alerts = proxy_json_get(
                k8s_client, am_ns, am_svc, am_port, "/api/v2/alerts"
            )
            alerts: list[dict[str, Any]] = []
            for item in raw_alerts if isinstance(raw_alerts, list) else []:
                labels = item.get("labels") or {}
                if not _alert_matches_service(labels, namespace, match_tokens):
                    continue
                annotations = item.get("annotations") or {}
                status_obj = item.get("status") or {}
                alerts.append(
                    {
                        "name": labels.get("alertname", "Alert"),
                        "severity": labels.get("severity", "warning"),
                        "state": status_obj.get("state", "active"),
                        "summary": annotations.get("summary")
                        or annotations.get("message")
                        or annotations.get("description")
                        or "",
                        "description": annotations.get("description") or "",
                        "starts_at": item.get("startsAt"),
                        "labels": labels,
                        "source": "alertmanager",
                    }
                )
            return alerts, True
        except Exception as e:
            logger.debug(f"Alertmanager query failed, falling back to Prometheus: {e}")

    if prom_info:
        prom_ns, prom_svc, prom_port = prom_info
        try:
            payload = proxy_json_get(
                k8s_client, prom_ns, prom_svc, prom_port, "/api/v1/alerts"
            )
            raw_alerts = (payload or {}).get("data", {}).get("alerts", []) if isinstance(payload, dict) else []
            alerts = []
            for item in raw_alerts:
                labels = item.get("labels") or {}
                if not _alert_matches_service(labels, namespace, match_tokens):
                    continue
                annotations = item.get("annotations") or {}
                alerts.append(
                    {
                        "name": labels.get("alertname", "Alert"),
                        "severity": labels.get("severity", "warning"),
                        "state": item.get("state", "firing"),
                        "summary": annotations.get("summary")
                        or annotations.get("message")
                        or annotations.get("description")
                        or "",
                        "description": annotations.get("description") or "",
                        "starts_at": item.get("activeAt"),
                        "labels": labels,
                        "source": "prometheus",
                    }
                )
            return alerts, False
        except Exception as e:
            logger.debug(f"Prometheus /api/v1/alerts query failed: {e}")

    return [], False


def _collect_k8s_overview_sync(
    cluster: K8sCluster,
    namespace: str,
    service_name: str,
    spec: ServiceOverviewSpec,
) -> dict[str, Any]:
    """Synchronously collect pods, services, PVCs, resource usage, and alerts from Kubernetes."""
    k8s_client = _build_k8s_client(cluster)
    core_v1 = client.CoreV1Api(k8s_client)
    custom_api = client.CustomObjectsApi(k8s_client)

    argocd_services: list[str] = []
    argocd_pvcs: list[str] = []
    if spec.discover_from_argocd:
        argocd_services, argocd_pvcs = _discover_argocd_resources(
            custom_api, service_name, namespace
        )

    # 1. Pods
    pods_by_name: dict[str, dict[str, Any]] = {}
    raw_pods_by_name: dict[str, Any] = {}
    pod_selectors = spec.pod_label_selectors or [f"app.kubernetes.io/instance={service_name}"]
    for selector in pod_selectors:
        try:
            pod_list = core_v1.list_namespaced_pod(
                namespace=namespace, label_selector=selector
            )
            for pod in getattr(pod_list, "items", None) or []:
                info = _extract_pod_info(pod)
                pods_by_name[info["name"]] = info
                raw_pods_by_name[info["name"]] = pod
        except Exception as e:
            logger.debug(f"Failed listing pods with selector '{selector}': {e}")

    pods = sorted(pods_by_name.values(), key=lambda p: p["name"])
    pod_names = set(pods_by_name.keys())

    # 2. Services
    services_by_name: dict[str, dict[str, Any]] = {}
    for selector in spec.service_label_selectors:
        try:
            svc_list = core_v1.list_namespaced_service(
                namespace=namespace, label_selector=selector
            )
            for svc in getattr(svc_list, "items", None) or []:
                info = _extract_service_info(svc, namespace)
                services_by_name[info["name"]] = info
        except Exception as e:
            logger.debug(f"Failed listing services with selector '{selector}': {e}")

    all_svc_names = list(dict.fromkeys([*spec.service_names, *argocd_services]))
    for svc_name in all_svc_names:
        if svc_name in services_by_name:
            continue
        try:
            svc = core_v1.read_namespaced_service(name=svc_name, namespace=namespace)
            info = _extract_service_info(svc, namespace)
            services_by_name[info["name"]] = info
        except Exception as e:
            logger.debug(f"Service '{svc_name}' not found in '{namespace}': {e}")

    services = sorted(services_by_name.values(), key=lambda s: s["name"])

    # 3. PVCs
    pvcs_by_name: dict[str, Any] = {}
    for selector in spec.pvc_label_selectors or [f"app.kubernetes.io/instance={service_name}"]:
        try:
            pvc_list = core_v1.list_namespaced_persistent_volume_claim(
                namespace=namespace, label_selector=selector
            )
            for pvc in getattr(pvc_list, "items", None) or []:
                pvc_name = getattr(getattr(pvc, "metadata", None), "name", None)
                if pvc_name:
                    pvcs_by_name[pvc_name] = pvc
        except Exception as e:
            logger.debug(f"Failed listing PVCs with selector '{selector}': {e}")

    for pvc_name in list(dict.fromkeys([*spec.pvc_names, *argocd_pvcs])):
        if pvc_name in pvcs_by_name:
            continue
        try:
            pvc = core_v1.read_namespaced_persistent_volume_claim(
                name=pvc_name, namespace=namespace
            )
            pvcs_by_name[pvc_name] = pvc
        except Exception as e:
            logger.debug(f"PVC '{pvc_name}' not found in '{namespace}': {e}")

    # 4. Resource Usage (Prometheus primary, metrics.k8s.io fallback for CPU/RAM)
    prom_info = find_prometheus_service(core_v1)
    prometheus_available = prom_info is not None
    cpu_by_pod: dict[str, float] = {}
    mem_by_pod: dict[str, float] = {}
    if prom_info:
        cpu_by_pod, mem_by_pod = query_prometheus_pod_usage(
            k8s_client, prom_info, namespace, pod_names
        )
    if not cpu_by_pod and not mem_by_pod and pod_names:
        cpu_by_pod, mem_by_pod = query_metrics_api_pod_usage(
            custom_api, namespace, pod_names, parse_k8s_cpu, parse_k8s_bytes_to_gib
        )

    for pod in pods:
        p_name = pod["name"]
        pod["cpu_used_cores"] = (
            round(cpu_by_pod[p_name], 4) if p_name in cpu_by_pod else None
        )
        pod["memory_used_gib"] = (
            round(mem_by_pod[p_name], 4) if p_name in mem_by_pod else None
        )

    raw_pvc_stats = (
        query_prometheus_volume_stats(
            core_v1, k8s_client, namespace=namespace, prom_info=prom_info
        )
        if prom_info and pvcs_by_name
        else {}
    )
    ordered_pvcs = [pvcs_by_name[name] for name in sorted(pvcs_by_name.keys())]
    pvs_items: list[Any] = []
    seen_pv_names: set[str] = set()
    for pvc in ordered_pvcs:
        vol_name = getattr(getattr(pvc, "spec", None), "volume_name", None)
        if not vol_name or vol_name in seen_pv_names:
            continue
        seen_pv_names.add(vol_name)
        try:
            pv = core_v1.read_persistent_volume(name=vol_name)
            if pv:
                pvs_items.append(pv)
        except Exception as e:
            logger.debug(f"Failed reading PV '{vol_name}': {e}")

    storage_classes: dict[str, bool] = {}
    if ordered_pvcs:
        try:
            storage_v1 = client.StorageV1Api(k8s_client)
            sc_res = storage_v1.list_storage_class()
            for sc in getattr(sc_res, "items", None) or []:
                sc_meta = getattr(sc, "metadata", None)
                sc_name = getattr(sc_meta, "name", None) if sc_meta else None
                if sc_name:
                    storage_classes[sc_name] = bool(
                        getattr(sc, "allow_volume_expansion", False)
                    )
        except Exception as e:
            logger.debug(f"Failed listing storage classes: {e}")

    raw_pods = list(raw_pods_by_name.values())
    pvc_pods = build_pvc_pod_map(raw_pods)
    pvc_nodes = build_pvc_node_map(raw_pods)
    pvc_items = build_pvcs_details(
        pvcs_items=ordered_pvcs,
        pvs_items=pvs_items,
        volume_stats=raw_pvc_stats,
        pvc_pods=pvc_pods,
        storage_classes=storage_classes,
    )
    pv_items = build_pvs_details(
        pvs_items=pvs_items,
        volume_stats=raw_pvc_stats,
        pvc_pods=pvc_pods,
        storage_classes=storage_classes,
        pvc_nodes=pvc_nodes,
    )
    storage_capacity_total = 0.0
    storage_used_total = 0.0
    has_storage_telemetry = False
    for item in pvc_items:
        item["phase"] = item["status"]
        storage_capacity_total += float(item.get("capacity_gib") or 0.0)
        if item.get("used_gib") is not None:
            has_storage_telemetry = True
            storage_used_total += float(item["used_gib"])

    resources = {
        "cpu": {
            "used_cores": round(sum(cpu_by_pod.values()), 4) if cpu_by_pod else None,
            "requested_cores": round(sum(p["cpu_requested_cores"] for p in pods), 4),
            "limit_cores": round(sum(p["cpu_limit_cores"] for p in pods), 4),
        },
        "memory": {
            "used_gib": round(sum(mem_by_pod.values()), 4) if mem_by_pod else None,
            "requested_gib": round(sum(p["memory_requested_gib"] for p in pods), 4),
            "limit_gib": round(sum(p["memory_limit_gib"] for p in pods), 4),
        },
        "storage": {
            "used_gib": round(storage_used_total, 3) if has_storage_telemetry else None,
            "capacity_gib": round(storage_capacity_total, 3),
            "cluster_id": cluster.id,
            "pvcs": pvc_items,
            "pvs": pv_items,
        },
    }

    # 5. Alerts
    match_tokens = {service_name, *spec.alert_match_names, *pod_names, *services_by_name.keys(), *pvcs_by_name.keys()}
    alerts, alertmanager_available = _query_alerts(
        k8s_client, core_v1, prom_info, namespace, match_tokens
    )

    return {
        "active": True,
        "namespace": namespace,
        "pods": pods,
        "services": services,
        "resources": resources,
        "alerts": alerts,
        "prometheus_available": prometheus_available,
        "alertmanager_available": alertmanager_available,
    }


async def _probe_service_ports(
    cluster: K8sCluster, namespace: str, services: list[dict[str, Any]]
) -> None:
    """Concurrently probe all TCP service ports via the project's citadel-probe agent."""
    tasks: list[tuple[dict[str, Any], Any]] = []
    for svc in services:
        host = f"{svc['name']}.{namespace}.svc.cluster.local"
        for port_entry in svc.get("ports") or []:
            port_num = port_entry.get("port")
            protocol = (port_entry.get("protocol") or "TCP").upper()
            if not port_num or protocol != "TCP":
                port_entry["probe"] = {
                    "status": "unknown",
                    "latency_ms": None,
                    "message": f"Skipping non-TCP protocol ({protocol})",
                }
                continue
            tasks.append(
                (
                    port_entry,
                    probe_tcp(
                        cluster,
                        namespace,
                        {
                            "host": host,
                            "port": int(port_num),
                            "tls": False,
                            "timeout_secs": 3,
                        },
                    ),
                )
            )

    if not tasks:
        return

    results = await asyncio.gather(*(t[1] for t in tasks), return_exceptions=True)
    for (port_entry, _), res in zip(tasks, results):
        if isinstance(res, ProbeClientError):
            port_entry["probe"] = {
                "status": "unknown",
                "latency_ms": None,
                "message": str(res),
            }
        elif isinstance(res, Exception):
            port_entry["probe"] = {
                "status": "unknown",
                "latency_ms": None,
                "message": str(res),
            }
        elif isinstance(res, dict):
            raw_status = str(res.get("status", "")).lower()
            mapped = "online" if raw_status in ("ok", "success", "online") else "offline"
            port_entry["probe"] = {
                "status": mapped,
                "latency_ms": res.get("latency_ms"),
                "message": res.get("message"),
            }


async def _get_cached_overview(cache_key: str) -> dict[str, Any] | None:
    """Fetch cached overview payload from Redis or in-memory fallback."""
    redis_client = None
    try:
        redis_client = _get_redis_client()
        raw = await redis_client.get(cache_key)
        if raw:
            return json.loads(raw)
    except Exception:
        entry = _memory_overview_cache.get(cache_key)
        if entry and entry[0] > time.monotonic():
            return entry[1]
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass
    return None


async def _set_cached_overview(cache_key: str, payload: dict[str, Any]) -> None:
    """Store overview payload in Redis (with short TTL) or in-memory fallback."""
    redis_client = None
    try:
        redis_client = _get_redis_client()
        await redis_client.set(
            cache_key, json.dumps(payload), ex=OVERVIEW_CACHE_TTL_SECONDS
        )
    except Exception:
        _memory_overview_cache[cache_key] = (
            time.monotonic() + OVERVIEW_CACHE_TTL_SECONDS,
            payload,
        )
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass


async def collect_platform_overview(
    cluster: K8sCluster,
    namespace: str,
    service_name: str,
    spec: ServiceOverviewSpec,
    refresh: bool = False,
) -> dict[str, Any]:
    """Collect live overview telemetry (pods, probed ports, resource usage, alerts) for a service."""
    cache_key = f"mw:overview:{cluster.id}:{namespace}:{service_name}"
    if not refresh:
        cached = await _get_cached_overview(cache_key)
        if cached is not None:
            return cached

    overview = await asyncio.to_thread(
        _collect_k8s_overview_sync, cluster, namespace, service_name, spec
    )
    await _probe_service_ports(cluster, namespace, overview.get("services") or [])
    await _set_cached_overview(cache_key, overview)
    return overview
