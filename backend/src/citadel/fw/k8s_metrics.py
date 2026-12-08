# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import json
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

BYTES_PER_GIB = float(1024**3)

PROMETHEUS_SELECTORS = (
    "app.kubernetes.io/name=prometheus",
    "app.kubernetes.io/name=kube-prometheus-stack-prometheus",
    "app=kube-prometheus-stack-prometheus",
)

ALERTMANAGER_SELECTORS = (
    "app.kubernetes.io/name=alertmanager",
    "app.kubernetes.io/name=kube-prometheus-stack-alertmanager",
    "app=kube-prometheus-stack-alertmanager",
)


def find_http_service(
    core_v1: Any,
    selectors: tuple[str, ...],
    default_port: int,
    preferred_port_names: tuple[str, ...] = ("http-web", "web", "http"),
) -> tuple[str, str, int] | None:
    """Locate an in-cluster HTTP service (namespace, name, port) matching any label selector."""
    for selector in selectors:
        try:
            svcs = core_v1.list_service_for_all_namespaces(label_selector=selector)
        except Exception as e:
            logger.debug(f"Failed to list service ({selector}): {e}")
            return None
        for svc in getattr(svcs, "items", None) or []:
            meta = getattr(svc, "metadata", None)
            spec = getattr(svc, "spec", None)
            if not meta or not spec:
                continue
            ports = getattr(spec, "ports", None) or []
            port_num = getattr(ports[0], "port", default_port) or default_port if ports else default_port
            for p in ports:
                if getattr(p, "name", None) in preferred_port_names or getattr(p, "port", None) == default_port:
                    port_num = getattr(p, "port", default_port) or default_port
                    break
            return meta.namespace, meta.name, port_num
    return None


def find_prometheus_service(core_v1: Any) -> tuple[str, str, int] | None:
    """Locate the Prometheus HTTP service (namespace, name, port) in the cluster."""
    return find_http_service(core_v1, PROMETHEUS_SELECTORS, default_port=9090)


def find_alertmanager_service(core_v1: Any) -> tuple[str, str, int] | None:
    """Locate the Alertmanager HTTP service (namespace, name, port) in the cluster."""
    return find_http_service(core_v1, ALERTMANAGER_SELECTORS, default_port=9093)


def proxy_json_get(
    k8s_client: Any,
    namespace: str,
    svc_name: str,
    port: int,
    subpath: str,
    query_params: list[tuple[str, str]] | None = None,
    timeout: int = 5,
) -> Any:
    """Perform a GET request against a cluster service via the Kubernetes API proxy.

    Uses response_type='object' so the Kubernetes Python ApiClient returns the
    parsed JSON dict/list directly instead of stringifying it with Python repr.
    """
    clean_subpath = subpath.lstrip("/")
    proxy_path = f"/api/v1/namespaces/{namespace}/services/{svc_name}:{port}/proxy/{clean_subpath}"
    resp = k8s_client.call_api(
        proxy_path,
        "GET",
        query_params=query_params or [],
        response_type="object",
        auth_settings=["BearerToken"],
        _return_http_data_only=True,
        _request_timeout=timeout,
    )
    return json.loads(resp) if isinstance(resp, str) else resp


def query_prometheus_instant(
    k8s_client: Any,
    prom_info: tuple[str, str, int],
    query: str,
    timeout: int = 5,
) -> list[dict[str, Any]]:
    """Run an instant PromQL query against Prometheus via the Kubernetes API proxy."""
    prom_ns, prom_svc, prom_port = prom_info
    payload = proxy_json_get(
        k8s_client,
        prom_ns,
        prom_svc,
        prom_port,
        "/api/v1/query",
        [("query", query)],
        timeout=timeout,
    )
    if isinstance(payload, dict):
        return (payload.get("data") or {}).get("result") or []
    return []


def query_prometheus_volume_stats(
    core_v1: Any,
    k8s_client: Any,
    namespace: str | None = None,
    prom_info: tuple[str, str, int] | None = None,
) -> dict[tuple[str, str], dict[str, float]]:
    """Query kubelet volume usage metrics from Prometheus via the Kubernetes API proxy.

    Returns a mapping of (namespace, persistentvolumeclaim) -> {used_bytes, capacity_bytes, available_bytes}.
    """
    svc_info = prom_info or find_prometheus_service(core_v1)
    if not svc_info:
        return {}

    metric_map = {
        "kubelet_volume_stats_used_bytes": "used_bytes",
        "kubelet_volume_stats_capacity_bytes": "capacity_bytes",
        "kubelet_volume_stats_available_bytes": "available_bytes",
    }
    stats: dict[tuple[str, str], dict[str, float]] = {}

    for prom_metric, field_name in metric_map.items():
        query = f'{prom_metric}{{namespace="{namespace}"}}' if namespace else prom_metric
        try:
            results = query_prometheus_instant(k8s_client, svc_info, query)
            for item in results:
                metric = item.get("metric") or {}
                ns = metric.get("namespace") or namespace
                pvc = metric.get("persistentvolumeclaim")
                val_pair = item.get("value") or []
                if not ns or not pvc or len(val_pair) < 2:
                    continue
                try:
                    val = float(val_pair[1])
                except (TypeError, ValueError):
                    continue
                stats.setdefault((ns, pvc), {})[field_name] = val
        except Exception as e:
            logger.debug(f"Failed to query Prometheus metric {prom_metric}: {e}")

    return stats


def query_prometheus_pod_usage(
    k8s_client: Any,
    prom_info: tuple[str, str, int],
    namespace: str,
    pod_names: set[str],
) -> tuple[dict[str, float], dict[str, float]]:
    """Query per-pod CPU (cores) and Memory (GiB) usage from Prometheus."""
    if not pod_names:
        return {}, {}
    cpu_by_pod: dict[str, float] = {}
    mem_by_pod: dict[str, float] = {}

    queries = (
        (
            f'sum by (pod) (rate(container_cpu_usage_seconds_total{{namespace="{namespace}",container!=""}}[2m]))',
            cpu_by_pod,
            1.0,
        ),
        (
            f'sum by (pod) (container_memory_working_set_bytes{{namespace="{namespace}",container!=""}})',
            mem_by_pod,
            BYTES_PER_GIB,
        ),
    )

    for query, target_map, divisor in queries:
        try:
            results = query_prometheus_instant(k8s_client, prom_info, query)
            for item in results:
                pod = (item.get("metric") or {}).get("pod")
                val_pair = item.get("value") or []
                if pod not in pod_names or len(val_pair) < 2:
                    continue
                try:
                    target_map[pod] = float(val_pair[1]) / divisor
                except (TypeError, ValueError):
                    continue
        except Exception as e:
            logger.debug(f"Prometheus pod usage query failed: {e}")

    return cpu_by_pod, mem_by_pod


def query_metrics_api_pod_usage(
    custom_api: Any,
    namespace: str,
    pod_names: set[str],
    parse_cpu_fn: Callable[[str | None], float],
    parse_bytes_to_gib_fn: Callable[[str | None], float],
) -> tuple[dict[str, float], dict[str, float]]:
    """Fallback query for per-pod CPU and Memory usage via Kubernetes metrics.k8s.io."""
    if not pod_names:
        return {}, {}
    cpu_by_pod: dict[str, float] = {}
    mem_by_pod: dict[str, float] = {}
    try:
        res = custom_api.list_namespaced_custom_object(
            group="metrics.k8s.io",
            version="v1beta1",
            namespace=namespace,
            plural="pods",
        )
        for item in res.get("items") or []:
            pod_name = (item.get("metadata") or {}).get("name")
            if pod_name not in pod_names:
                continue
            cpu_total = 0.0
            mem_total = 0.0
            for c in item.get("containers") or []:
                usage = c.get("usage") or {}
                cpu_total += parse_cpu_fn(usage.get("cpu"))
                mem_total += parse_bytes_to_gib_fn(usage.get("memory"))
            cpu_by_pod[pod_name] = cpu_total
            mem_by_pod[pod_name] = mem_total
    except Exception as e:
        logger.debug(f"metrics.k8s.io pod query unavailable in '{namespace}': {e}")
    return cpu_by_pod, mem_by_pod
