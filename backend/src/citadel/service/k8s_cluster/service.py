# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
import ipaddress
import json
import logging
import math
import re
import tempfile
import threading
from collections.abc import AsyncIterator
from typing import Any

import yaml
from kubernetes import client, config
from kubernetes.client.rest import ApiException
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select

from citadel.crypto import encrypt_password
from citadel.fw.argocd_drift import (
    diff_argo_source,
    extract_helm_chart_version,
    has_argo_source_drift,
)
from citadel.fw.k8s_metrics import (
    find_prometheus_service as _find_prometheus_service,
    query_prometheus_volume_stats,
)
from citadel.fw.exc import FieldValidationError
from citadel.service import Service, before_create, before_update
from citadel.fw.model import ts_now
from citadel.service.stack.model import Stack
from citadel.tasks.poll_coordinator import schedule_k8s_cluster_poll
from .model import (
    DEFAULT_NODE_ROLES,
    DEFAULT_TOPOLOGY_LEVELS,
    K8sCluster,
    K8sClusterStatus,
    K8sClusterType,
)
from . import permission

logger = logging.getLogger(__name__)

_UNSET = object()

_LABEL_PREFIX_RE = re.compile(
    r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$"
)
_LABEL_NAME_RE = re.compile(r"^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$")
_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$",
    re.IGNORECASE,
)


def normalize_default_ingress_domain(value: str | None) -> str | None:
    """Normalize and validate a cluster default ingress domain; empty becomes None."""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    while cleaned.startswith("*."):
        cleaned = cleaned[2:]
    cleaned = cleaned.rstrip(".").lower()
    if not cleaned:
        return None
    if not _DOMAIN_RE.match(cleaned):
        raise ValueError(
            f"Invalid default ingress domain '{value}'. Provide a valid domain name such as 'cluster.example.com'."
        )
    return cleaned


def resolve_effective_cluster_domain(
    default_ingress_domain: str | None,
    lb_ips: list[str] | None = None,
) -> str | None:
    """Return normalized default_ingress_domain, or an sslip.io fallback domain derived from LoadBalancer IPs."""
    cleaned = (default_ingress_domain or "").strip().lstrip("*.").rstrip(".").lower()
    if cleaned:
        return cleaned
    for target in lb_ips or []:
        candidate = str(target or "").strip()
        if not candidate:
            continue
        try:
            addr = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if addr.version == 4:
            return f"{candidate.replace('.', '-')}.sslip.io"
        if addr.version == 6:
            return f"{candidate.replace(':', '-')}.sslip.io"
    return None

PROTECTED_NODE_LABELS = frozenset(
    {
        "kubernetes.io/hostname",
        "kubernetes.io/os",
        "kubernetes.io/arch",
        "beta.kubernetes.io/os",
        "beta.kubernetes.io/arch",
    }
)
PROTECTED_NODE_LABEL_PREFIXES = (
    "k3s.io/",
    "k3s.cattle.io/",
)
PROTECTED_NODE_LABEL_SUFFIX_PREFIXES = (
    ".k3s.io/",
    ".k3s.cattle.io/",
)
PROTECTED_NODE_ROLES = frozenset({"control-plane", "master", "etcd"})


def is_protected_node_label(key: str) -> bool:
    """Return True if the node label key is system- or K3s-managed and must not be modified."""
    if key in PROTECTED_NODE_LABELS:
        return True
    if key.startswith(PROTECTED_NODE_LABEL_PREFIXES):
        return True
    if "/" in key:
        prefix = key.split("/", 1)[0] + "/"
        if prefix.endswith(PROTECTED_NODE_LABEL_SUFFIX_PREFIXES):
            return True
    return False

NVIDIA_GPU_LABEL = "nvidia.com/gpu.present"
NVIDIA_PCI_LABEL = "feature.node.kubernetes.io/pci-10de.present"
AMD_GPU_LABEL = "amd.com/gpu.present"
AMD_PCI_LABEL = "feature.node.kubernetes.io/pci-1002.present"


def validate_k8s_label_key(key: str) -> str:
    """Validate a Kubernetes label key (optional DNS prefix + name)."""
    if not isinstance(key, str) or not key:
        raise ValueError("Label key must be a non-empty string")
    if key.count("/") > 1:
        raise ValueError(f"Invalid label key '{key}': multiple '/' characters")
    if "/" in key:
        prefix, name = key.split("/", 1)
        if not prefix or len(prefix) > 253 or not _LABEL_PREFIX_RE.match(prefix):
            raise ValueError(f"Invalid label key prefix '{prefix}'")
    else:
        name = key
    if not name or len(name) > 63 or not _LABEL_NAME_RE.match(name):
        raise ValueError(f"Invalid label key name '{name}'")
    return key


def validate_k8s_label_value(value: str) -> str:
    """Validate a Kubernetes label value."""
    if not isinstance(value, str):
        raise ValueError("Label value must be a string")
    if value == "":
        return value
    if len(value) > 63 or not _LABEL_NAME_RE.match(value):
        raise ValueError(f"Invalid label value '{value}'")
    return value


def validate_role_name(role: str) -> str:
    """Validate a user-defined Kubernetes node role name."""
    if not isinstance(role, str) or not role:
        raise ValueError("Role name must be a non-empty string")
    if role in PROTECTED_NODE_ROLES:
        raise ValueError(f"Role '{role}' is system-managed and cannot be modified")
    if len(role) > 63 or not _LABEL_NAME_RE.match(role):
        raise ValueError(f"Invalid role name '{role}'")
    return role


def sanitize_topology_label_value(value: str) -> str:
    """Convert a hierarchical topology value (possibly containing '/') into a valid K8s label value."""
    return value.replace("/", "-")


def validate_topology_value(value: str, allow_slash: bool = False) -> str:
    """Validate a topology tier value, optionally allowing '/' for hierarchical rack paths."""
    if not isinstance(value, str) or not value:
        raise ValueError("Topology value must be a non-empty string")
    if not allow_slash:
        return validate_k8s_label_value(value)
    if value.startswith("/") or value.endswith("/") or "//" in value:
        raise ValueError(f"Invalid hierarchical topology value '{value}'")
    for segment in value.split("/"):
        if not segment or not _LABEL_NAME_RE.match(segment):
            raise ValueError(f"Invalid segment '{segment}' in topology value '{value}'")
    sanitized = sanitize_topology_label_value(value)
    if len(sanitized) > 63:
        raise ValueError(f"Topology value '{value}' exceeds 63 characters")
    return value

_BYTE_UNITS_TO_GIB: dict[str, float] = {
    "Ki": 1024 / (1024**3),
    "Mi": (1024**2) / (1024**3),
    "Gi": 1.0,
    "Ti": 1024.0,
    "Pi": 1024.0**2,
    "Ei": 1024.0**3,
    "KB": 1000 / (1024**3),
    "MB": (1000**2) / (1024**3),
    "GB": (1000**3) / (1024**3),
    "TB": (1000**4) / (1024**3),
    "k": 1000 / (1024**3),
    "K": 1000 / (1024**3),
    "M": (1000**2) / (1024**3),
    "G": (1000**3) / (1024**3),
    "T": (1000**4) / (1024**3),
    "P": (1000**5) / (1024**3),
    "E": (1000**6) / (1024**3),
}


def parse_k8s_cpu(res: str | None) -> float:
    """Parse a Kubernetes CPU quantity string into cores."""
    if not res:
        return 0.0
    val = str(res).strip()
    if not val:
        return 0.0
    try:
        if val.endswith("n"):
            return float(val[:-1]) / 1_000_000_000
        if val.endswith("u"):
            return float(val[:-1]) / 1_000_000
        if val.endswith("m"):
            return float(val[:-1]) / 1000
        return float(val)
    except ValueError:
        return 0.0


def parse_k8s_bytes_to_gib(res: str | None) -> float:
    """Parse a Kubernetes memory or storage quantity string into GiB."""
    if not res:
        return 0.0
    val = str(res).strip()
    if not val:
        return 0.0
    for suffix, multiplier in _BYTE_UNITS_TO_GIB.items():
        if val.endswith(suffix):
            try:
                return float(val[: -len(suffix)]) * multiplier
            except ValueError:
                return 0.0
    try:
        return float(val) / (1024**3)
    except ValueError:
        return 0.0


def _extract_container_requests(container) -> tuple[float, float, float]:
    """Extract (cpu_cores, ram_gib, ephemeral_gib) requests from a container spec."""
    resources = getattr(container, "resources", None)
    requests = getattr(resources, "requests", None) or {}
    return (
        parse_k8s_cpu(requests.get("cpu")),
        parse_k8s_bytes_to_gib(requests.get("memory")),
        parse_k8s_bytes_to_gib(requests.get("ephemeral-storage")),
    )


def compute_pod_requests(pod) -> tuple[float, float, float]:
    """Compute effective (cpu_cores, ram_gib, ephemeral_gib) requests for a pod."""
    spec = getattr(pod, "spec", None)
    if not spec:
        return (0.0, 0.0, 0.0)

    cpu_sum = 0.0
    ram_sum = 0.0
    eph_sum = 0.0
    for container in getattr(spec, "containers", None) or []:
        c_cpu, c_ram, c_eph = _extract_container_requests(container)
        cpu_sum += c_cpu
        ram_sum += c_ram
        eph_sum += c_eph

    init_cpu_max = 0.0
    init_ram_max = 0.0
    init_eph_max = 0.0
    for init_container in getattr(spec, "init_containers", None) or []:
        ic_cpu, ic_ram, ic_eph = _extract_container_requests(init_container)
        if getattr(init_container, "restart_policy", None) == "Always":
            cpu_sum += ic_cpu
            ram_sum += ic_ram
            eph_sum += ic_eph
        else:
            init_cpu_max = max(init_cpu_max, ic_cpu)
            init_ram_max = max(init_ram_max, ic_ram)
            init_eph_max = max(init_eph_max, ic_eph)

    return (
        max(cpu_sum, init_cpu_max),
        max(ram_sum, init_ram_max),
        max(eph_sum, init_eph_max),
    )


def build_nodes_details(
    nodes_items: list[Any],
    pods_items: list[Any],
    topology_levels: list[dict[str, str]] | None = None,
) -> tuple[
    dict[str, str],
    list[str],
    float,
    float,
    float,
    float,
    list[dict[str, Any]],
]:
    """Aggregate node health, capacity, labels, topology, GPU info, and pod utilization per node."""
    pod_requests_by_node: dict[str, list[float]] = {}
    for pod in pods_items or []:
        phase = getattr(getattr(pod, "status", None), "phase", None)
        if phase in ("Succeeded", "Failed"):
            continue
        node_name = getattr(getattr(pod, "spec", None), "node_name", None)
        if not node_name:
            continue
        p_cpu, p_ram, p_eph = compute_pod_requests(pod)
        acc = pod_requests_by_node.setdefault(node_name, [0.0, 0.0, 0.0])
        acc[0] += p_cpu
        acc[1] += p_ram
        acc[2] += p_eph

    nodes_status: dict[str, str] = {}
    node_ips: list[str] = []
    cpu_total = 0.0
    ram_total = 0.0
    cpu_allocated = 0.0
    ram_allocated = 0.0
    nodes_details: list[dict[str, Any]] = []

    for node in nodes_items or []:
        name = node.metadata.name
        status = "Unknown"
        for cond in getattr(node.status, "conditions", None) or []:
            if cond.type == "Ready":
                status = "Ready" if cond.status == "True" else "NotReady"
                break
        nodes_status[name] = status

        internal_ip = None
        external_ip = None
        for addr in getattr(node.status, "addresses", None) or []:
            if addr.type in ["InternalIP", "ExternalIP"] and addr.address not in node_ips:
                node_ips.append(addr.address)
            if addr.type == "InternalIP" and not internal_ip:
                internal_ip = addr.address
            elif addr.type == "ExternalIP" and not external_ip:
                external_ip = addr.address

        capacity = getattr(node.status, "capacity", None) or {}
        node_cpu_total = parse_k8s_cpu(capacity.get("cpu"))
        node_ram_total = parse_k8s_bytes_to_gib(capacity.get("memory"))
        node_eph_total = parse_k8s_bytes_to_gib(capacity.get("ephemeral-storage"))

        req_cpu, req_ram, req_eph = pod_requests_by_node.get(name, [0.0, 0.0, 0.0])

        cpu_total += node_cpu_total
        ram_total += node_ram_total
        cpu_allocated += req_cpu
        ram_allocated += req_ram

        created_at = getattr(node.metadata, "creation_timestamp", None)
        raw_labels = getattr(node.metadata, "labels", None)
        labels = dict(raw_labels) if isinstance(raw_labels, dict) else {}
        roles = sorted(
            key.split("node-role.kubernetes.io/", 1)[1]
            for key in labels
            if key.startswith("node-role.kubernetes.io/")
            and key.split("node-role.kubernetes.io/", 1)[1]
        )

        levels = topology_levels or DEFAULT_TOPOLOGY_LEVELS
        topology = {
            lvl["name"]: labels[lvl["key"]]
            for lvl in levels
            if lvl.get("key") in labels and labels[lvl["key"]] != ""
        }

        def _parse_int(val: Any) -> int:
            try:
                return int(val)
            except (TypeError, ValueError):
                return 0

        nvidia_cap = _parse_int(capacity.get("nvidia.com/gpu"))
        amd_cap = _parse_int(capacity.get("amd.com/gpu"))
        intel_cap = _parse_int(capacity.get("intel.com/gpu"))

        gpu_vendor: str | None = None
        gpu_count = 0
        if (
            nvidia_cap > 0
            or labels.get(NVIDIA_GPU_LABEL) == "true"
            or labels.get(NVIDIA_PCI_LABEL) == "true"
        ):
            gpu_vendor = "nvidia"
            gpu_count = nvidia_cap
        elif (
            amd_cap > 0
            or labels.get(AMD_GPU_LABEL) == "true"
            or labels.get(AMD_PCI_LABEL) == "true"
        ):
            gpu_vendor = "amd"
            gpu_count = amd_cap
        elif intel_cap > 0:
            gpu_vendor = "intel"
            gpu_count = intel_cap

        gpu_product = (
            labels.get("nvidia.com/gpu.product")
            or labels.get("amd.com/gpu.product")
            or None
        )

        node_info = getattr(node.status, "node_info", None)
        version = getattr(node_info, "kubelet_version", None) if node_info else None

        nodes_details.append(
            {
                "hostname": name,
                "ip": internal_ip or external_ip,
                "status": status,
                "roles": roles,
                "labels": labels,
                "topology": topology,
                "gpu_vendor": gpu_vendor,
                "gpu_count": gpu_count,
                "gpu_product": gpu_product,
                "creation_timestamp": created_at.isoformat() if created_at else None,
                "version": version,
                "cpu_total": round(node_cpu_total, 4),
                "cpu_requested": round(req_cpu, 4),
                "ram_total": round(node_ram_total, 4),
                "ram_requested": round(req_ram, 4),
                "ephemeral_storage_total": round(node_eph_total, 4),
                "ephemeral_storage_requested": round(req_eph, 4),
            }
        )

    return (
        nodes_status,
        node_ips,
        cpu_total,
        ram_total,
        cpu_allocated,
        ram_allocated,
        nodes_details,
    )


_PV_NODE_TOPOLOGY_KEYS = (
    "kubernetes.io/hostname",
    "openebs.io/nodename",
    "topology.kubernetes.io/hostname",
)


def _extract_pv_node_name(pv: Any) -> str | None:
    """Extract the target node hostname from a PersistentVolume's nodeAffinity."""
    spec = getattr(pv, "spec", None)
    node_affinity = getattr(spec, "node_affinity", None) if spec else None
    required = getattr(node_affinity, "required", None) if node_affinity else None
    terms = getattr(required, "node_selector_terms", None) or []
    matches: dict[str, str] = {}
    for term in terms:
        for expr in getattr(term, "match_expressions", None) or []:
            key = getattr(expr, "key", None)
            if (
                key in _PV_NODE_TOPOLOGY_KEYS
                and getattr(expr, "operator", None) == "In"
            ):
                values = getattr(expr, "values", None) or []
                if values and key not in matches:
                    matches[key] = values[0]
    for key in _PV_NODE_TOPOLOGY_KEYS:
        if key in matches:
            return matches[key]
    return None


class VolumeInUseError(ValueError):
    """Raised when a PV or PVC cannot be deleted because it is Bound or mounted by an active pod."""


def format_k8s_storage_quantity(size_gib: float) -> str:
    """Format a storage size in GiB as a clean Kubernetes resource quantity string."""
    if abs(size_gib - round(size_gib)) < 1e-6:
        return f"{int(round(size_gib))}Gi"
    return f"{math.ceil(size_gib * 1024)}Mi"


def build_pvc_pod_map(pods_items: list[Any]) -> dict[tuple[str, str], list[str]]:
    """Map (namespace, pvc_name) to sorted active pod names mounting that PVC."""
    mapping: dict[tuple[str, str], set[str]] = {}
    for pod in pods_items or []:
        meta = getattr(pod, "metadata", None)
        spec = getattr(pod, "spec", None)
        status = getattr(pod, "status", None)
        if not meta or not spec:
            continue
        phase = getattr(status, "phase", None) if status else None
        if phase in ("Succeeded", "Failed"):
            continue
        namespace = getattr(meta, "namespace", None)
        pod_name = getattr(meta, "name", None)
        if not namespace or not pod_name:
            continue
        for volume in getattr(spec, "volumes", None) or []:
            pvc_ref = getattr(volume, "persistent_volume_claim", None)
            claim_name = getattr(pvc_ref, "claim_name", None) if pvc_ref else None
            if claim_name:
                mapping.setdefault((namespace, claim_name), set()).add(pod_name)
    return {key: sorted(names) for key, names in mapping.items()}


def build_pvc_node_map(pods_items: list[Any]) -> dict[tuple[str, str], str]:
    """Map (namespace, pvc_name) to the scheduled node name of an active pod mounting it."""
    candidates: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for pod in pods_items or []:
        meta = getattr(pod, "metadata", None)
        spec = getattr(pod, "spec", None)
        status = getattr(pod, "status", None)
        if not meta or not spec:
            continue
        phase = getattr(status, "phase", None) if status else None
        if phase in ("Succeeded", "Failed"):
            continue
        namespace = getattr(meta, "namespace", None)
        pod_name = getattr(meta, "name", None)
        node_name = getattr(spec, "node_name", None)
        if not namespace or not pod_name or not node_name:
            continue
        for volume in getattr(spec, "volumes", None) or []:
            pvc_ref = getattr(volume, "persistent_volume_claim", None)
            claim_name = getattr(pvc_ref, "claim_name", None) if pvc_ref else None
            if claim_name:
                candidates.setdefault((namespace, claim_name), []).append((pod_name, node_name))
    return {
        key: sorted(entries, key=lambda item: item[0])[0][1]
        for key, entries in candidates.items()
    }


def build_pvs_details(
    pvs_items: list[Any],
    volume_stats: dict[tuple[str, str], dict[str, float]] | None = None,
    pvc_pods: dict[tuple[str, str], list[str]] | None = None,
    storage_classes: dict[str, bool] | None = None,
    pvc_nodes: dict[tuple[str, str], str] | None = None,
) -> list[dict[str, Any]]:
    """Build normalized PersistentVolume inventory and disk utilization entries."""
    stats_lookup = volume_stats or {}
    pods_lookup = pvc_pods or {}
    nodes_lookup = pvc_nodes or {}
    sc_lookup = storage_classes or {}
    bytes_per_gib = float(1024**3)
    details: list[dict[str, Any]] = []

    for pv in pvs_items or []:
        meta = getattr(pv, "metadata", None)
        spec = getattr(pv, "spec", None)
        status = getattr(pv, "status", None)
        if not meta or not spec:
            continue

        capacity_map = getattr(spec, "capacity", None) or {}
        capacity_gib = parse_k8s_bytes_to_gib(capacity_map.get("storage"))
        claim_ref = getattr(spec, "claim_ref", None)
        claim_namespace = getattr(claim_ref, "namespace", None) if claim_ref else None
        claim_name = getattr(claim_ref, "name", None) if claim_ref else None
        created_at = getattr(meta, "creation_timestamp", None)
        storage_class = getattr(spec, "storage_class_name", None)

        used_gib: float | None = None
        available_gib: float | None = None
        utilization_pct: float | None = None
        attached_pods: list[str] = []

        if claim_namespace and claim_name:
            attached_pods = list(pods_lookup.get((claim_namespace, claim_name), []))
            stat = stats_lookup.get((claim_namespace, claim_name))
            if stat and "used_bytes" in stat:
                used_bytes = stat["used_bytes"]
                cap_bytes = stat.get("capacity_bytes") or (capacity_gib * bytes_per_gib)
                avail_bytes = stat.get("available_bytes")
                used_gib = round(used_bytes / bytes_per_gib, 4)
                if avail_bytes is not None:
                    available_gib = round(avail_bytes / bytes_per_gib, 4)
                elif cap_bytes > 0:
                    available_gib = round(max(0.0, cap_bytes - used_bytes) / bytes_per_gib, 4)
                if cap_bytes > 0:
                    utilization_pct = round(min(100.0, (used_bytes / cap_bytes) * 100.0), 2)

        details.append(
            {
                "name": meta.name,
                "storage_class": storage_class,
                "capacity_gib": round(capacity_gib, 4),
                "status": getattr(status, "phase", None) or "Unknown",
                "reclaim_policy": getattr(spec, "persistent_volume_reclaim_policy", None),
                "access_modes": list(getattr(spec, "access_modes", None) or []),
                "claim_namespace": claim_namespace,
                "claim_name": claim_name,
                "node_name": _extract_pv_node_name(pv)
                or (
                    nodes_lookup.get((claim_namespace, claim_name))
                    if claim_namespace and claim_name
                    else None
                ),
                "used_gib": used_gib,
                "available_gib": available_gib,
                "utilization_pct": utilization_pct,
                "attached_pods": attached_pods,
                "is_attached": bool(attached_pods),
                "allow_volume_expansion": bool(sc_lookup.get(storage_class, False))
                if storage_class
                else False,
                "creation_timestamp": created_at.isoformat() if created_at else None,
            }
        )

    return details


def extract_pod_info(pod: Any) -> dict[str, Any]:
    """Normalize a Kubernetes Pod object into a summary dictionary."""
    meta = getattr(pod, "metadata", None)
    spec = getattr(pod, "spec", None)
    status = getattr(pod, "status", None)

    containers = getattr(spec, "containers", None) or []
    init_containers = getattr(spec, "init_containers", None) or []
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
        "namespace": getattr(meta, "namespace", None),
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
        "containers": [
            getattr(c, "name", "") for c in containers if getattr(c, "name", None)
        ],
        "init_containers": [
            getattr(c, "name", "") for c in init_containers if getattr(c, "name", None)
        ],
    }


def build_pvcs_details(
    pvcs_items: list[Any],
    pvs_items: list[Any] | None = None,
    volume_stats: dict[tuple[str, str], dict[str, float]] | None = None,
    pvc_pods: dict[tuple[str, str], list[str]] | None = None,
    storage_classes: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Build normalized PersistentVolumeClaim inventory with PV reclaim policy and usage."""
    stats_lookup = volume_stats or {}
    pods_lookup = pvc_pods or {}
    sc_lookup = storage_classes or {}
    bytes_per_gib = float(1024**3)

    pv_by_name: dict[str, Any] = {}
    for pv in pvs_items or []:
        pv_meta = getattr(pv, "metadata", None)
        if pv_meta and getattr(pv_meta, "name", None):
            pv_by_name[pv_meta.name] = pv

    details: list[dict[str, Any]] = []
    for pvc in pvcs_items or []:
        meta = getattr(pvc, "metadata", None)
        spec = getattr(pvc, "spec", None)
        status = getattr(pvc, "status", None)
        if not meta or not spec:
            continue

        namespace = getattr(meta, "namespace", None)
        name = getattr(meta, "name", None)
        if not namespace or not name:
            continue

        storage_class = getattr(spec, "storage_class_name", None)
        volume_name = getattr(spec, "volume_name", None)
        bound_pv = pv_by_name.get(volume_name) if volume_name else None
        bound_pv_spec = getattr(bound_pv, "spec", None) if bound_pv else None
        reclaim_policy = (
            getattr(bound_pv_spec, "persistent_volume_reclaim_policy", None)
            if bound_pv_spec
            else None
        )

        status_cap = (getattr(status, "capacity", None) or {}) if status else {}
        spec_resources = getattr(spec, "resources", None)
        spec_requests = (getattr(spec_resources, "requests", None) or {}) if spec_resources else {}
        pv_cap = (getattr(bound_pv_spec, "capacity", None) or {}) if bound_pv_spec else {}
        raw_storage = (
            status_cap.get("storage")
            or spec_requests.get("storage")
            or pv_cap.get("storage")
        )
        capacity_gib = parse_k8s_bytes_to_gib(raw_storage)

        used_gib: float | None = None
        available_gib: float | None = None
        utilization_pct: float | None = None
        stat = stats_lookup.get((namespace, name))
        if stat and "used_bytes" in stat:
            used_bytes = stat["used_bytes"]
            cap_bytes = stat.get("capacity_bytes") or (capacity_gib * bytes_per_gib)
            avail_bytes = stat.get("available_bytes")
            used_gib = round(used_bytes / bytes_per_gib, 4)
            if avail_bytes is not None:
                available_gib = round(avail_bytes / bytes_per_gib, 4)
            elif cap_bytes > 0:
                available_gib = round(max(0.0, cap_bytes - used_bytes) / bytes_per_gib, 4)
            if cap_bytes > 0:
                utilization_pct = round(min(100.0, (used_bytes / cap_bytes) * 100.0), 2)

        attached_pods = list(pods_lookup.get((namespace, name), []))
        created_at = getattr(meta, "creation_timestamp", None)

        details.append(
            {
                "name": name,
                "namespace": namespace,
                "status": (getattr(status, "phase", None) if status else None) or "Unknown",
                "volume_name": volume_name,
                "storage_class": storage_class,
                "reclaim_policy": reclaim_policy,
                "access_modes": list(getattr(spec, "access_modes", None) or []),
                "capacity_gib": round(capacity_gib, 4),
                "used_gib": used_gib,
                "available_gib": available_gib,
                "utilization_pct": utilization_pct,
                "attached_pods": attached_pods,
                "is_attached": bool(attached_pods),
                "allow_volume_expansion": bool(sc_lookup.get(storage_class, False))
                if storage_class
                else False,
                "creation_timestamp": created_at.isoformat() if created_at else None,
            }
        )

    return details


class K8sClusterService(Service[K8sCluster]):
    permissions = permission

    @classmethod
    def model_class(cls) -> type[K8sCluster]:
        return K8sCluster

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Kubernetes cluster configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity, stack version, and description.",
                "order": 0,
                "fields": [
                    "name",
                    "title",
                    "environment",
                    "stack_id",
                    "default_ingress_domain",
                    "description",
                ],
            },
            {
                "id": "connection",
                "label": "Connection & Credentials",
                "description": "Cluster connection type and kubeconfig credentials.",
                "order": 1,
                "fields": ["type", "kubeconfig"],
            },
            {
                "id": "topology",
                "label": "Topology",
                "description": "Node topology hierarchy levels and placement configuration.",
                "order": 2,
                "fields": ["topology_config"],
            },
        ]

    async def on_state_requested(self, model: K8sCluster):
        """Trigger a deduplicated background poll when cluster state is viewed."""
        await schedule_k8s_cluster_poll(model.id)

    @before_create
    async def _ensure_stack_id_on_create(self, model: K8sCluster):
        """Ensure stack_id is always populated (defaulting to latest stack) and valid."""
        if model.stack_id is None:
            res = await self.session.exec(select(Stack).order_by(Stack.id.desc()))
            default_stack = res.first()
            if not default_stack:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message="Stack is required (no stacks available)",
                )
            model.stack_id = default_stack.id
        else:
            existing = await self.session.get(Stack, model.stack_id)
            if not existing:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message=f"Stack ID {model.stack_id} not found",
                )

    @before_create
    async def _validate_default_ingress_domain_on_create(self, model: K8sCluster):
        """Normalize and validate default_ingress_domain when creating a cluster."""
        try:
            model.default_ingress_domain = normalize_default_ingress_domain(
                model.default_ingress_domain
            )
        except ValueError as exc:
            raise FieldValidationError(
                field_location=["default_ingress_domain"],
                message=str(exc),
            ) from exc

    @before_update
    async def _validate_default_ingress_domain_on_update(self, model: K8sCluster, data: K8sCluster):
        """Normalize and validate default_ingress_domain when updating a cluster."""
        if "default_ingress_domain" in getattr(data, "model_fields_set", set()):
            try:
                data.default_ingress_domain = normalize_default_ingress_domain(
                    data.default_ingress_domain
                )
            except ValueError as exc:
                raise FieldValidationError(
                    field_location=["default_ingress_domain"],
                    message=str(exc),
                ) from exc

    @before_update
    async def _validate_stack_id_on_update(self, model: K8sCluster, data: K8sCluster):
        """Ensure stack_id cannot be cleared, references an existing Stack, and is k8s-compatible."""
        if "stack_id" in getattr(data, "model_fields_set", set()):
            if data.stack_id is None:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message="Stack cannot be cleared",
                )
            existing = await self.session.get(Stack, data.stack_id)
            if not existing:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message=f"Stack ID {data.stack_id} not found",
                )
            stmt = select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == model.id
            )
            status_row = (await self.session.exec(stmt)).one_or_none()
            if (
                status_row
                and status_row.k8s_version
                and not existing.is_k8s_version_compatible(status_row.k8s_version)
            ):
                supported = ", ".join(existing.supported_k8s_versions)
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message=(
                        f"Stack '{existing.title or existing.name}' does not support "
                        f"Kubernetes {status_row.k8s_version} (supported: {supported})"
                    ),
                )

    async def delete(self, model_id: int):
        """Delete cluster and its associated status record."""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == model_id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if status_model:
            await self.session.delete(status_model)
        await super().delete(model_id)

    async def _resolve_expected_argo_sources(
        self, model: K8sCluster
    ) -> dict[str, dict[str, Any]]:
        """Render expected ArgoCD Application spec.source dicts for drift detection."""
        # Imported here to avoid circular import with actions.py, which registers on K8sClusterService.
        from .actions import get_cluster_integrations_for_stack, get_integration_action_class
        from citadel.service.stack.model import Stack

        stack = (
            await self.session.get(Stack, model.stack_id)
            if getattr(model, "stack_id", None)
            else None
        )
        expected_sources: dict[str, dict[str, Any]] = {}
        for key, _, _ in get_cluster_integrations_for_stack(stack):
            if key == "argocd":
                continue
            try:
                action_cls = get_integration_action_class(key)
                action = action_cls(model, self)
                action.session = self.session
                manifest = await action.render_manifest()
                if not manifest:
                    continue
                parsed = yaml.safe_load(manifest)
                if not isinstance(parsed, dict):
                    continue
                app_name = parsed.get("metadata", {}).get("name")
                source = parsed.get("spec", {}).get("source")
                if app_name and isinstance(source, dict):
                    expected_sources[app_name] = source
            except Exception as e:
                logger.debug(f"Could not render expected manifest for {key}: {e}")
        return expected_sources

    async def _resolve_expected_argocd_versions(
        self, model: K8sCluster
    ) -> tuple[str, str]:
        """Resolve expected ArgoCD (chart_version, main_image_tag) from the cluster's stack."""
        if not getattr(model, "stack_id", None):
            return "", ""

        from .actions import InstallArgoCDAction

        try:
            action = InstallArgoCDAction(model, self)
            action.session = self.session
            _, _, chart_version = await action.resolve_integration_chart(
                "argocd", "main", "https://argoproj.github.io/argo-helm", "argo/argo-cd", ""
            )
            _, main_tag = await action.resolve_integration_image("argocd", "main")
            return chart_version or "", main_tag or ""
        except Exception as e:
            logger.debug(f"Could not resolve expected ArgoCD version: {e}")
            return "", ""

    async def poll_status(self, model: K8sCluster):
        """Poll cluster status and update K8sClusterStatus"""
        logger.info(f"Polling status for k8s_cluster {model.name}")

        try:
            expected_argo_sources = await self._resolve_expected_argo_sources(model)
            expected_argo_chart_version, expected_argo_main_tag = (
                await self._resolve_expected_argocd_versions(model)
            )

            def _get_version(pod):
                version = pod.metadata.labels.get("app.kubernetes.io/version")
                if not version and pod.spec.containers:
                    # Try to extract from image tag
                    image = pod.spec.containers[0].image
                    if ":" in image:
                        version = image.split(":")[-1]
                return version

            def _get_k8s_info():
                conf = client.Configuration()
                if model.type == K8sClusterType.IN_CLUSTER:
                    config.load_incluster_config(client_configuration=conf)
                else:
                    if not model.kubeconfig:
                        raise ValueError(f"Cluster {model.name} has no kubeconfig")
                    with tempfile.NamedTemporaryFile(mode="w") as kf:
                        kf.write(model.kubeconfig)
                        kf.flush()
                        config.load_kube_config(config_file=kf.name, client_configuration=conf)

                conf.request_timeout = 10
                k8s_client = client.ApiClient(conf)
                core_v1 = client.CoreV1Api(k8s_client)
                version_api = client.VersionApi(k8s_client)

                # Get Version
                ver = version_api.get_code()
                k8s_version = ver.git_version

                # Get immutable cluster UID from kube-system namespace
                cluster_uid = None
                try:
                    kube_sys_ns = core_v1.read_namespace(name="kube-system")
                    if kube_sys_ns and kube_sys_ns.metadata:
                        cluster_uid = kube_sys_ns.metadata.uid
                except Exception as e:
                    logger.warning(f"Failed to read kube-system UID for cluster {model.name}: {e}")

                # Get Nodes and Pods for per-node resource utilization
                nodes = core_v1.list_node()
                node_count = len(nodes.items)
                all_pods_items = []
                try:
                    all_pods = core_v1.list_pod_for_all_namespaces()
                    all_pods_items = all_pods.items or []
                except Exception as e:
                    logger.warning(f"Failed to list pods for node requests: {e}")

                topology_levels = (
                    model.topology_config.get("levels")
                    if isinstance(model.topology_config, dict)
                    else None
                )
                (
                    nodes_status,
                    node_ips,
                    cpu_total,
                    ram_total,
                    cpu_allocated,
                    ram_allocated,
                    nodes_details,
                ) = build_nodes_details(
                    nodes.items,
                    all_pods_items,
                    topology_levels=topology_levels,
                )

                pvs_items = []
                try:
                    pvs_res = core_v1.list_persistent_volume()
                    pvs_items = getattr(pvs_res, "items", None) or []
                except Exception as e:
                    logger.warning(f"Failed to list persistent volumes: {e}")

                pvcs_items = []
                try:
                    pvcs_res = core_v1.list_persistent_volume_claim_for_all_namespaces()
                    pvcs_items = getattr(pvcs_res, "items", None) or []
                except Exception as e:
                    logger.warning(f"Failed to list persistent volume claims: {e}")

                storage_classes: dict[str, bool] = {}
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
                    logger.warning(f"Failed to list storage classes: {e}")

                pvc_pods = build_pvc_pod_map(all_pods_items)
                pvc_nodes = build_pvc_node_map(all_pods_items)
                volume_stats = (
                    query_prometheus_volume_stats(core_v1, k8s_client)
                    if (pvs_items or pvcs_items)
                    else {}
                )
                pvs_details = build_pvs_details(
                    pvs_items,
                    volume_stats=volume_stats,
                    pvc_pods=pvc_pods,
                    storage_classes=storage_classes,
                    pvc_nodes=pvc_nodes,
                )
                pvcs_details = build_pvcs_details(
                    pvcs_items,
                    pvs_items=pvs_items,
                    volume_stats=volume_stats,
                    pvc_pods=pvc_pods,
                    storage_classes=storage_classes,
                )

                def _pod_readiness(pods_items) -> tuple[str, str]:
                    if not pods_items:
                        return "pending", "Waiting for pods"
                    ready_count = 0
                    has_error = False
                    for pod in pods_items:
                        phase = getattr(getattr(pod, "status", None), "phase", None)
                        statuses = (
                            getattr(getattr(pod, "status", None), "container_statuses", None)
                            or []
                        )
                        if phase == "Running" and any(
                            getattr(c, "ready", False) for c in statuses
                        ):
                            ready_count += 1
                        elif phase in ("Failed", "Unknown"):
                            has_error = True
                        else:
                            for c in statuses:
                                waiting = getattr(
                                    getattr(c, "state", None), "waiting", None
                                )
                                reason = getattr(waiting, "reason", None) if waiting else None
                                if reason in (
                                    "CrashLoopBackOff",
                                    "ErrImagePull",
                                    "ImagePullBackOff",
                                    "CreateContainerConfigError",
                                ):
                                    has_error = True
                                    break
                    total = len(pods_items)
                    if ready_count == total and total > 0:
                        return "online", f"Pods: {ready_count}/{total} ready"
                    if has_error:
                        return "error", f"Pods: {ready_count}/{total} ready (error)"
                    return "pending", f"Pods: {ready_count}/{total} ready"

                argo_apps: dict[str, dict] = {}
                try:
                    custom_api = client.CustomObjectsApi(k8s_client)
                    apps_resp = custom_api.list_namespaced_custom_object(
                        group="argoproj.io",
                        version="v1alpha1",
                        namespace="argocd",
                        plural="applications",
                    )
                    for app_obj in (apps_resp or {}).get("items", []):
                        app_name = app_obj.get("metadata", {}).get("name")
                        if app_name:
                            argo_apps[app_name] = app_obj
                except Exception as e:
                    logger.debug(f"Could not list ArgoCD applications: {e}")

                def _integration_status(
                    installed: bool,
                    version: str | None,
                    pods_items: list,
                    argo_app_name: str | None = None,
                ) -> tuple[dict[str, Any], bool]:
                    if argo_app_name and argo_app_name in argo_apps:
                        app_obj = argo_apps[argo_app_name]
                        sync_st = (
                            app_obj.get("status", {})
                            .get("sync", {})
                            .get("status", "Unknown")
                        )
                        health_st = (
                            app_obj.get("status", {})
                            .get("health", {})
                            .get("status", "Unknown")
                        )
                        expected_src = expected_argo_sources.get(argo_app_name)
                        drift_changes = diff_argo_source(expected_src, app_obj)
                        drifted = bool(drift_changes) or has_argo_source_drift(
                            expected_src, app_obj
                        )
                        if health_st == "Healthy" and drifted:
                            st = "outdated"
                            msg = f"Config outdated (Sync: {sync_st}, Health: {health_st})"
                        elif health_st == "Healthy":
                            st = "online"
                            msg = f"Sync: {sync_st}, Health: {health_st}"
                        elif health_st in (
                            "Progressing",
                            "Suspended",
                            "Missing",
                        ) or sync_st in ("Unknown", "OutOfSync"):
                            st = "pending"
                            msg = f"Sync: {sync_st}, Health: {health_st}"
                        else:
                            st = "error"
                            msg = f"Sync: {sync_st}, Health: {health_st}"
                        result_payload: dict[str, Any] = {
                            "status": st,
                            "version": version,
                            "message": msg,
                            "drifted": drifted,
                        }
                        if drifted and drift_changes:
                            result_payload["drift_details"] = [
                                {
                                    "app_name": argo_app_name,
                                    "changes": drift_changes,
                                }
                            ]
                        return result_payload, True
                    if installed:
                        st, msg = _pod_readiness(pods_items)
                        return (
                            {"status": st, "version": version, "message": msg},
                            True,
                        )
                    return (
                        {
                            "status": "offline",
                            "version": None,
                            "message": "Not installed",
                        },
                        False,
                    )

                def _get_envoy_gateway_lb_ips() -> list[str]:
                    """Extract LoadBalancer IPs/hostnames from the single cluster Envoy Gateway Service."""
                    ips: list[str] = []
                    try:
                        lb_svcs = core_v1.list_namespaced_service(
                            namespace="envoy-gateway-system",
                            label_selector="gateway.envoyproxy.io/owning-gatewayclass=envoy-gateway",
                        )
                        candidates = [
                            s
                            for s in (lb_svcs.items or [])
                            if getattr(getattr(s, "spec", None), "type", None)
                            == "LoadBalancer"
                            and "-project-gateway-"
                            not in (getattr(getattr(s, "metadata", None), "name", "") or "")
                        ]
                        if not candidates:
                            all_svcs = core_v1.list_namespaced_service(
                                namespace="envoy-gateway-system"
                            )
                            candidates = [
                                s
                                for s in (all_svcs.items or [])
                                if getattr(getattr(s, "spec", None), "type", None)
                                == "LoadBalancer"
                                and "-project-gateway-"
                                not in (getattr(getattr(s, "metadata", None), "name", "") or "")
                            ]
                        for svc_obj in candidates:
                            lb_status = getattr(
                                getattr(svc_obj, "status", None), "load_balancer", None
                            )
                            ingress_list = (
                                getattr(lb_status, "ingress", None) if lb_status else None
                            )
                            for ing in ingress_list or []:
                                target = getattr(ing, "ip", None) or getattr(
                                    ing, "hostname", None
                                )
                                if target and target not in ips:
                                    ips.append(target)
                    except Exception as e:
                        logger.debug(
                            f"Could not fetch Envoy Gateway LoadBalancer IPs: {e}"
                        )
                    return ips

                def _has_merge_gateways_enabled() -> bool:
                    """Return True if EnvoyProxy/envoy-gateway-config has spec.mergeGateways=true."""
                    try:
                        ep = custom_api.get_namespaced_custom_object(
                            group="gateway.envoyproxy.io",
                            version="v1alpha1",
                            namespace="envoy-gateway-system",
                            plural="envoyproxies",
                            name="envoy-gateway-config",
                        )
                        return bool(
                            isinstance(ep, dict)
                            and (ep.get("spec") or {}).get("mergeGateways") is True
                        )
                    except ApiException as exc:
                        if exc.status == 404:
                            return False
                        logger.debug(f"Could not read envoy-gateway-config: {exc}")
                        return True
                    except Exception as e:
                        logger.debug(f"Could not read envoy-gateway-config: {e}")
                        return True

                def _get_argocd_ingress_url() -> str | None:
                    """Return live ArgoCD HTTPS URL only when argocd-gateway exists with a listener hostname."""
                    try:
                        gw = custom_api.get_namespaced_custom_object(
                            group="gateway.networking.k8s.io",
                            version="v1",
                            namespace="argocd",
                            plural="gateways",
                            name="argocd-gateway",
                        )
                        if isinstance(gw, dict):
                            listeners = (gw.get("spec") or {}).get("listeners") or []
                            for listener in listeners:
                                hostname = (
                                    listener.get("hostname")
                                    if isinstance(listener, dict)
                                    else None
                                )
                                if hostname:
                                    return f"https://{hostname}"
                    except Exception as e:
                        logger.debug(f"argocd-gateway not available: {e}")
                    return None

                def _get_argocd_initial_admin_password() -> str | None:
                    """Fetch and encrypt the ArgoCD initial admin password from Kubernetes."""
                    try:
                        secret_obj = core_v1.read_namespaced_secret(
                            name="argocd-initial-admin-secret",
                            namespace="argocd",
                        )
                        data = getattr(secret_obj, "data", None)
                        if isinstance(data, dict) and data.get("password"):
                            raw_pw = base64.b64decode(data["password"]).decode("utf-8")
                            return encrypt_password(raw_pw)
                    except Exception as e:
                        logger.debug(
                            f"Could not fetch ArgoCD initial admin secret: {e}"
                        )
                    return None

                # Check ArgoCD
                argocd_installed = False
                argocd_version = None
                argocd_pods = []
                argocd_url = None
                argocd_username = None
                argocd_initial_password = None
                secrets = None
                try:
                    secrets = core_v1.list_secret_for_all_namespaces(
                        label_selector="owner=helm"
                    )
                except Exception as e:
                    logger.warning(f"Failed to list Helm secrets: {e}")

                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.argocd"):
                                argocd_installed = True
                                break

                    if not argocd_installed:
                        svcs = core_v1.list_service_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=argocd-server"
                        )
                        if svcs.items:
                            argocd_installed = True

                    if argocd_installed:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=argocd-server"
                        )
                        argocd_pods = pods.items or []
                        if argocd_pods:
                            argocd_version = _get_version(argocd_pods[0])
                        argocd_username = "admin"
                        argocd_initial_password = _get_argocd_initial_admin_password()
                except Exception as e:
                    logger.warning(f"Failed to check ArgoCD presence: {e}")

                # Check Cert Manager
                cert_manager_installed = False
                cert_manager_version = None
                cert_manager_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith(
                                "sh.helm.release.v1.cert-manager"
                            ):
                                cert_manager_installed = True
                                break
                    if not cert_manager_installed:
                        svcs = core_v1.list_service_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=cert-manager"
                        )
                        if svcs.items:
                            cert_manager_installed = True

                    if cert_manager_installed or "cert-manager" in argo_apps:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=cert-manager"
                        )
                        cert_manager_pods = pods.items or []
                        if cert_manager_pods:
                            cert_manager_version = _get_version(cert_manager_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check Cert Manager presence: {e}")

                # Check CNPG
                cnpg_installed = False
                cnpg_version = None
                cnpg_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.cnpg-operator"):
                                cnpg_installed = True
                                break
                    if not cnpg_installed:
                        svcs = core_v1.list_service_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=cloudnative-pg"
                        )
                        if svcs.items:
                            cnpg_installed = True

                    if cnpg_installed or "cnpg-operator" in argo_apps:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=cloudnative-pg"
                        )
                        cnpg_pods = pods.items or []
                        if cnpg_pods:
                            cnpg_version = _get_version(cnpg_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check CNPG presence: {e}")


                # Check Envoy Gateway
                envoy_gateway_installed = False
                envoy_gateway_version = None
                envoy_gateway_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.eg") or secret.metadata.name.startswith("sh.helm.release.v1.envoy-gateway"):
                                envoy_gateway_installed = True
                                break
                    if not envoy_gateway_installed:
                        svcs = core_v1.list_service_for_all_namespaces(
                            label_selector="control-plane=envoy-gateway"
                        )
                        if not svcs.items:
                            svcs = core_v1.list_service_for_all_namespaces(
                                label_selector="app.kubernetes.io/name=gateway-helm"
                            )
                        if not svcs.items:
                            svcs = core_v1.list_service_for_all_namespaces(
                                label_selector="app.kubernetes.io/name=envoy-gateway"
                            )
                        if svcs.items:
                            envoy_gateway_installed = True

                    if envoy_gateway_installed or "envoy-gateway" in argo_apps:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="control-plane=envoy-gateway"
                        )
                        if not pods.items:
                            pods = core_v1.list_pod_for_all_namespaces(
                                label_selector="app.kubernetes.io/name=gateway-helm"
                            )
                        if not pods.items:
                            pods = core_v1.list_pod_for_all_namespaces(
                                label_selector="app.kubernetes.io/name=envoy-gateway"
                            )
                        envoy_gateway_pods = pods.items or []
                        if envoy_gateway_pods:
                            envoy_gateway_version = _get_version(envoy_gateway_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check Envoy Gateway presence: {e}")

                # Check Kafka Operator
                kafka_operator_installed = False
                kafka_operator_version = None
                kafka_operator_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.strimzi-kafka-operator") or secret.metadata.name.startswith("sh.helm.release.v1.kafka-operator"):
                                kafka_operator_installed = True
                                break
                    pods = core_v1.list_pod_for_all_namespaces(
                        label_selector="app.kubernetes.io/name=strimzi-kafka-operator"
                    )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=kafka-operator"
                        )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="name=strimzi-cluster-operator"
                        )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="strimzi.io/kind=cluster-operator"
                        )
                    kafka_operator_pods = pods.items or []
                    if kafka_operator_pods:
                        kafka_operator_installed = True
                        kafka_operator_version = _get_version(kafka_operator_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check Kafka Operator presence: {e}")

                # Check NiFiKop Operator
                nifikop_installed = False
                nifikop_version = None
                nifikop_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.nifikop"):
                                nifikop_installed = True
                                break
                    pods = core_v1.list_pod_for_all_namespaces(
                        label_selector="app.kubernetes.io/name=nifikop"
                    )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="control-plane=nifikop"
                        )
                    nifikop_pods = pods.items or []
                    if nifikop_pods:
                        if not nifikop_installed:
                            nifikop_installed = True
                        nifikop_version = _get_version(nifikop_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check NiFiKop Operator presence: {e}")

                # Check Doris Operator
                doris_operator_installed = False
                doris_operator_version = None
                doris_operator_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.doris-operator") or secret.metadata.name.startswith("sh.helm.release.v1.selectdb-doris-operator"):
                                doris_operator_installed = True
                                break
                    pods = core_v1.list_pod_for_all_namespaces(
                        label_selector="app.kubernetes.io/name=doris-operator"
                    )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="control-plane=doris-operator"
                        )
                    doris_operator_pods = pods.items or []
                    if doris_operator_pods:
                        if not doris_operator_installed:
                            doris_operator_installed = True
                        doris_operator_version = _get_version(doris_operator_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check Doris Operator presence: {e}")

                # Check FoundationDB Operator
                fdb_operator_installed = False
                fdb_operator_version = None
                fdb_operator_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if secret.metadata.name.startswith("sh.helm.release.v1.fdb-operator"):
                                fdb_operator_installed = True
                                break
                    pods = core_v1.list_pod_for_all_namespaces(
                        label_selector="app.kubernetes.io/name=fdb-operator"
                    )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app=fdb-kubernetes-operator-controller-manager"
                        )
                    fdb_operator_pods = pods.items or []
                    if fdb_operator_pods:
                        if not fdb_operator_installed:
                            fdb_operator_installed = True
                        fdb_operator_version = _get_version(fdb_operator_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check FoundationDB Operator presence: {e}")

                # Check kube-prometheus-stack
                kube_prometheus_stack_installed = False
                kube_prometheus_stack_version = None
                kube_prometheus_stack_pods = []
                try:
                    if secrets:
                        for secret in secrets.items:
                            if (
                                secret.metadata.name.startswith("sh.helm.release.v1.kube-prometheus-stack")
                                or secret.metadata.name.startswith("sh.helm.release.v1.prometheus-operator")
                            ):
                                kube_prometheus_stack_installed = True
                                break
                    pods = core_v1.list_pod_for_all_namespaces(
                        label_selector="app.kubernetes.io/name=prometheus"
                    )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app.kubernetes.io/name=kube-prometheus-stack-prometheus"
                        )
                    if not pods.items:
                        pods = core_v1.list_pod_for_all_namespaces(
                            label_selector="app=kube-prometheus-stack-prometheus"
                        )
                    kube_prometheus_stack_pods = pods.items or []
                    if kube_prometheus_stack_pods:
                        if not kube_prometheus_stack_installed:
                            kube_prometheus_stack_installed = True
                        kube_prometheus_stack_version = _get_version(kube_prometheus_stack_pods[0])
                except Exception as e:
                    logger.warning(f"Failed to check kube-prometheus-stack presence: {e}")

                argocd_st, argocd_installed = _integration_status(
                    argocd_installed, argocd_version, argocd_pods
                )
                if argocd_installed:
                    argocd_chart_version = extract_helm_chart_version(
                        getattr(secrets, "items", None), "argocd"
                    )
                    argo_drifted = False
                    argo_drift_changes: list[dict[str, Any]] = []
                    if (
                        expected_argo_main_tag
                        and argocd_version
                        and argocd_version != expected_argo_main_tag
                    ):
                        argo_drifted = True
                        argo_drift_changes.append({
                            "path": "image.tag",
                            "change_type": "modified",
                            "live": argocd_version,
                            "expected": expected_argo_main_tag,
                        })
                    elif (
                        expected_argo_chart_version
                        and argocd_chart_version
                        and argocd_chart_version != expected_argo_chart_version
                    ):
                        argo_drifted = True
                        argo_drift_changes.append({
                            "path": "chartVersion",
                            "change_type": "modified",
                            "live": argocd_chart_version,
                            "expected": expected_argo_chart_version,
                        })

                    argocd_st["drifted"] = argo_drifted
                    if argo_drift_changes:
                        argocd_st["drift_details"] = [
                            {
                                "app_name": "argocd",
                                "changes": argo_drift_changes,
                            }
                        ]
                    if argo_drifted and argocd_st.get("status") == "online":
                        installed_ver = argocd_version or argocd_chart_version
                        expected_ver = expected_argo_main_tag or expected_argo_chart_version
                        argocd_st["status"] = "outdated"
                        argocd_st["message"] = (
                            f"Version outdated (installed: {installed_ver}, expected: {expected_ver})"
                        )
                    argocd_st["url"] = argocd_url
                    argocd_st["username"] = argocd_username
                    argocd_st["initial_admin_password"] = argocd_initial_password
                cert_manager_st, cert_manager_installed = _integration_status(
                    cert_manager_installed, cert_manager_version, cert_manager_pods, "cert-manager"
                )
                cnpg_st, cnpg_installed = _integration_status(
                    cnpg_installed, cnpg_version, cnpg_pods, "cnpg-operator"
                )
                envoy_gateway_st, envoy_gateway_installed = _integration_status(
                    envoy_gateway_installed, envoy_gateway_version, envoy_gateway_pods, "envoy-gateway"
                )
                envoy_lb_ips = _get_envoy_gateway_lb_ips() if envoy_gateway_installed else []
                envoy_gateway_st["load_balancer_ips"] = envoy_lb_ips
                if envoy_gateway_installed and not _has_merge_gateways_enabled():
                    envoy_gateway_st["drifted"] = True
                    if envoy_gateway_st.get("status") == "online":
                        envoy_gateway_st["status"] = "outdated"
                    envoy_gateway_st["message"] = (
                        "EnvoyProxy missing mergeGateways: true — run Core Integrations Sync"
                    )
                effective_domain = resolve_effective_cluster_domain(
                    model.default_ingress_domain, envoy_lb_ips
                )
                if effective_domain:
                    envoy_gateway_st["effective_domain"] = effective_domain
                argocd_gw_url = _get_argocd_ingress_url() if argocd_installed else None
                if argocd_installed:
                    argocd_st["url"] = argocd_gw_url
                if (
                    envoy_gateway_installed
                    and argocd_installed
                    and effective_domain
                    and not argocd_gw_url
                    and not envoy_gateway_st.get("drifted")
                ):
                    envoy_gateway_st["drifted"] = True
                    if envoy_gateway_st.get("status") == "online":
                        envoy_gateway_st["status"] = "outdated"
                    envoy_gateway_st["message"] = (
                        "ArgoCD ingress route missing — run Core Integrations Sync"
                    )
                kafka_operator_st, kafka_operator_installed = _integration_status(
                    kafka_operator_installed, kafka_operator_version, kafka_operator_pods, "kafka-operator"
                )
                nifikop_st, nifikop_installed = _integration_status(
                    nifikop_installed, nifikop_version, nifikop_pods, "nifikop-operator"
                )
                doris_operator_st, doris_operator_installed = _integration_status(
                    doris_operator_installed, doris_operator_version, doris_operator_pods, "doris-operator"
                )
                fdb_operator_st, fdb_operator_installed = _integration_status(
                    fdb_operator_installed, fdb_operator_version, fdb_operator_pods, "fdb-operator"
                )
                kube_prometheus_stack_st, kube_prometheus_stack_installed = _integration_status(
                    kube_prometheus_stack_installed,
                    kube_prometheus_stack_version,
                    kube_prometheus_stack_pods,
                    "kube-prometheus-stack",
                )

                integrations_status = {
                    "argocd": argocd_st,
                    "cert_manager": cert_manager_st,
                    "cnpg": cnpg_st,
                    "envoy_gateway": envoy_gateway_st,
                    "kafka_operator": kafka_operator_st,
                    "nifikop": nifikop_st,
                    "doris_operator": doris_operator_st,
                    "fdb_operator": fdb_operator_st,
                    "kube_prometheus_stack": kube_prometheus_stack_st,
                }

                return {
                    "cluster_uid": cluster_uid,
                    "k8s_version": k8s_version,
                    "node_count": node_count,
                    "nodes_status": nodes_status,
                    "nodes_details": nodes_details,
                    "pvs_details": pvs_details,
                    "pvcs_details": pvcs_details,
                    "cpu_total": cpu_total,
                    "cpu_allocated": cpu_allocated,
                    "ram_total": ram_total,
                    "ram_allocated": ram_allocated,
                    "argocd_installed": argocd_installed,
                    "argocd_version": argocd_version,
                    "cert_manager_installed": cert_manager_installed,
                    "cert_manager_version": cert_manager_version,
                    "cnpg_installed": cnpg_installed,
                    "cnpg_version": cnpg_version,

                    "envoy_gateway_installed": envoy_gateway_installed,
                    "envoy_gateway_version": envoy_gateway_version,
                    "kafka_operator_installed": kafka_operator_installed,
                    "kafka_operator_version": kafka_operator_version,
                    "nifikop_installed": nifikop_installed,
                    "nifikop_version": nifikop_version,
                    "doris_operator_installed": doris_operator_installed,
                    "doris_operator_version": doris_operator_version,
                    "fdb_operator_installed": fdb_operator_installed,
                    "fdb_operator_version": fdb_operator_version,
                    "kube_prometheus_stack_installed": kube_prometheus_stack_installed,
                    "kube_prometheus_stack_version": kube_prometheus_stack_version,
                    "integrations_status": integrations_status,
                    "node_ips": node_ips,
                }

            info = await asyncio.to_thread(_get_k8s_info)

            # Update database
            stmt = select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == model.id
            )
            result = await self.session.exec(stmt)
            status_model = result.one_or_none()

            if not status_model:
                status_model = K8sClusterStatus(k8s_cluster_id=model.id)
                self.session.add(status_model)

            status_model.status = "online"
            if info.get("cluster_uid"):
                status_model.cluster_uid = info["cluster_uid"]
            status_model.k8s_version = info["k8s_version"]
            status_model.node_count = info["node_count"]
            status_model.nodes_status = info["nodes_status"]
            status_model.nodes_details = info["nodes_details"]
            status_model.pvs_details = info["pvs_details"]
            status_model.pvcs_details = info["pvcs_details"]
            status_model.cpu_total = info["cpu_total"]
            status_model.cpu_allocated = info["cpu_allocated"]
            status_model.ram_total = info["ram_total"]
            status_model.ram_allocated = info["ram_allocated"]
            status_model.argocd_installed = info["argocd_installed"]
            status_model.argocd_version = info["argocd_version"]
            status_model.cert_manager_installed = info["cert_manager_installed"]
            status_model.cert_manager_version = info["cert_manager_version"]
            status_model.cnpg_installed = info["cnpg_installed"]
            status_model.cnpg_version = info["cnpg_version"]

            status_model.envoy_gateway_installed = info["envoy_gateway_installed"]
            status_model.envoy_gateway_version = info["envoy_gateway_version"]
            status_model.kafka_operator_installed = info["kafka_operator_installed"]
            status_model.kafka_operator_version = info["kafka_operator_version"]
            status_model.nifikop_installed = info["nifikop_installed"]
            status_model.nifikop_version = info["nifikop_version"]
            status_model.doris_operator_installed = info["doris_operator_installed"]
            status_model.doris_operator_version = info["doris_operator_version"]
            status_model.fdb_operator_installed = info["fdb_operator_installed"]
            status_model.fdb_operator_version = info["fdb_operator_version"]
            status_model.kube_prometheus_stack_installed = info["kube_prometheus_stack_installed"]
            status_model.kube_prometheus_stack_version = info["kube_prometheus_stack_version"]
            status_model.integrations_status = info["integrations_status"]
            status_model.node_ips = info["node_ips"]
            status_model.last_update = ts_now()
            status_model.message = None

        except Exception as e:
            logger.error(f"Failed to poll status for cluster {model.name}: {e}")
            stmt = select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == model.id
            )
            result = await self.session.exec(stmt)
            status_model = result.one_or_none()
            if not status_model:
                status_model = K8sClusterStatus(k8s_cluster_id=model.id)
                self.session.add(status_model)
            status_model.status = "error"
            status_model.message = f"Cluster is unreachable: {str(e)}"
            status_model.last_update = ts_now()

            # Workaround circular import: PlatformService imports k8s_cluster
            from citadel.platform_service.base import PlatformService
            await PlatformService.mark_cluster_services_unreachable(
                self.session, model.id, model.name, str(e)
            )

        await self.session.flush()

    @classmethod
    def _get_k8s_api_client(cls, model: K8sCluster) -> client.ApiClient:
        """Build a synchronous Kubernetes ApiClient for the given cluster."""
        conf = client.Configuration()
        if model.type == K8sClusterType.IN_CLUSTER:
            config.load_incluster_config(client_configuration=conf)
        else:
            if not model.kubeconfig:
                raise ValueError(f"Cluster {model.name} has no kubeconfig")
            with tempfile.NamedTemporaryFile(mode="w") as kf:
                kf.write(model.kubeconfig)
                kf.flush()
                config.load_kube_config(config_file=kf.name, client_configuration=conf)
        conf.request_timeout = 10
        return client.ApiClient(conf)

    @classmethod
    def _get_core_v1_client(cls, model: K8sCluster) -> client.CoreV1Api:
        """Build a synchronous Kubernetes CoreV1Api client for the given cluster."""
        return client.CoreV1Api(cls._get_k8s_api_client(model))

    @classmethod
    def _get_storage_v1_client(cls, model: K8sCluster) -> client.StorageV1Api:
        """Build a synchronous Kubernetes StorageV1Api client for the given cluster."""
        return client.StorageV1Api(cls._get_k8s_api_client(model))

    @staticmethod
    def _resize_pvc_sync(
        core_v1: client.CoreV1Api,
        storage_v1: client.StorageV1Api,
        namespace: str,
        pvc_name: str,
        new_size_gib: float,
        pv_name: str | None = None,
    ) -> dict[str, Any]:
        """Validate StorageClass expansion and increase-only size, then patch the PVC."""
        pvc = core_v1.read_namespaced_persistent_volume_claim(
            name=pvc_name,
            namespace=namespace,
        )
        pvc_status = getattr(pvc, "status", None)
        pvc_phase = getattr(pvc_status, "phase", None) if pvc_status else None
        if pvc_phase != "Bound":
            raise ValueError(
                f"PersistentVolumeClaim '{namespace}/{pvc_name}' must be Bound to resize (current phase: {pvc_phase or 'Unknown'})."
            )

        pvc_spec = getattr(pvc, "spec", None)
        storage_class_name = getattr(pvc_spec, "storage_class_name", None) if pvc_spec else None
        if not storage_class_name:
            raise ValueError(
                f"PersistentVolumeClaim '{namespace}/{pvc_name}' has no StorageClass and cannot be expanded."
            )

        sc = storage_v1.read_storage_class(name=storage_class_name)
        if not bool(getattr(sc, "allow_volume_expansion", False)):
            raise ValueError(
                f"StorageClass '{storage_class_name}' does not allow volume expansion."
            )

        status_cap = (getattr(pvc_status, "capacity", None) or {}) if pvc_status else {}
        spec_resources = getattr(pvc_spec, "resources", None) if pvc_spec else None
        spec_requests = (getattr(spec_resources, "requests", None) or {}) if spec_resources else {}
        current_raw = status_cap.get("storage") or spec_requests.get("storage")
        current_gib = parse_k8s_bytes_to_gib(current_raw)
        if new_size_gib <= current_gib:
            raise ValueError(
                f"New size ({new_size_gib:.2f} GiB) must be greater than current size ({current_gib:.2f} GiB)."
            )

        requested_quantity = format_k8s_storage_quantity(new_size_gib)
        core_v1.patch_namespaced_persistent_volume_claim(
            name=pvc_name,
            namespace=namespace,
            body={"spec": {"resources": {"requests": {"storage": requested_quantity}}}},
        )

        return {
            "status": "success",
            "pv_name": pv_name or (getattr(pvc_spec, "volume_name", None) if pvc_spec else None),
            "pvc_namespace": namespace,
            "pvc_name": pvc_name,
            "previous_size_gib": round(current_gib, 4),
            "requested_size_gib": round(new_size_gib, 4),
            "requested_quantity": requested_quantity,
        }

    async def delete_volume(self, model: K8sCluster, pv_name: str) -> dict[str, Any]:
        """Delete a non-Bound, unattached PersistentVolume from the Kubernetes cluster."""

        def _delete() -> dict[str, Any]:
            core_v1 = self._get_core_v1_client(model)
            pv = core_v1.read_persistent_volume(name=pv_name)
            pv_status = getattr(pv, "status", None)
            phase = getattr(pv_status, "phase", None) if pv_status else None
            if phase == "Bound":
                raise VolumeInUseError(
                    f"Cannot delete Bound PersistentVolume '{pv_name}'. Delete its PersistentVolumeClaim first."
                )

            pv_spec = getattr(pv, "spec", None)
            claim_ref = getattr(pv_spec, "claim_ref", None) if pv_spec else None
            claim_ns = getattr(claim_ref, "namespace", None) if claim_ref else None
            claim_name = getattr(claim_ref, "name", None) if claim_ref else None
            if claim_ns and claim_name:
                pods_res = core_v1.list_namespaced_pod(namespace=claim_ns)
                pods_map = build_pvc_pod_map(getattr(pods_res, "items", None) or [])
                attached_pods = pods_map.get((claim_ns, claim_name), [])
                if attached_pods:
                    raise VolumeInUseError(
                        f"Cannot delete PersistentVolume '{pv_name}' because it is still referenced by active pod(s): {', '.join(attached_pods)}."
                    )

            reclaim_policy = (
                getattr(pv_spec, "persistent_volume_reclaim_policy", None) if pv_spec else None
            )
            core_v1.delete_persistent_volume(name=pv_name)
            return {
                "status": "success",
                "deleted_pv": pv_name,
                "reclaim_policy": reclaim_policy,
            }

        return await asyncio.to_thread(_delete)

    async def delete_pvc(
        self, model: K8sCluster, namespace: str, pvc_name: str
    ) -> dict[str, Any]:
        """Delete an unattached PersistentVolumeClaim from the Kubernetes cluster."""

        def _delete() -> dict[str, Any]:
            core_v1 = self._get_core_v1_client(model)
            pvc = core_v1.read_namespaced_persistent_volume_claim(
                name=pvc_name,
                namespace=namespace,
            )
            pods_res = core_v1.list_namespaced_pod(namespace=namespace)
            pods_map = build_pvc_pod_map(getattr(pods_res, "items", None) or [])
            attached_pods = pods_map.get((namespace, pvc_name), [])
            if attached_pods:
                raise VolumeInUseError(
                    f"Cannot delete PersistentVolumeClaim '{namespace}/{pvc_name}' because it is mounted by active pod(s): {', '.join(attached_pods)}."
                )

            pvc_spec = getattr(pvc, "spec", None)
            volume_name = getattr(pvc_spec, "volume_name", None) if pvc_spec else None
            reclaim_policy = None
            if volume_name:
                try:
                    pv = core_v1.read_persistent_volume(name=volume_name)
                    pv_spec = getattr(pv, "spec", None)
                    reclaim_policy = (
                        getattr(pv_spec, "persistent_volume_reclaim_policy", None)
                        if pv_spec
                        else None
                    )
                except ApiException as exc:
                    if exc.status != 404:
                        raise

            core_v1.delete_namespaced_persistent_volume_claim(
                name=pvc_name,
                namespace=namespace,
            )
            return {
                "status": "success",
                "deleted_pvc": f"{namespace}/{pvc_name}",
                "volume_name": volume_name,
                "reclaim_policy": reclaim_policy,
            }

        return await asyncio.to_thread(_delete)

    async def resize_volume(
        self, model: K8sCluster, pv_name: str, new_size_gib: float
    ) -> dict[str, Any]:
        """Resize (increase only) a Bound PersistentVolume via its PersistentVolumeClaim."""

        def _resize() -> dict[str, Any]:
            core_v1 = self._get_core_v1_client(model)
            storage_v1 = self._get_storage_v1_client(model)
            pv = core_v1.read_persistent_volume(name=pv_name)
            pv_status = getattr(pv, "status", None)
            phase = getattr(pv_status, "phase", None) if pv_status else None
            pv_spec = getattr(pv, "spec", None)
            claim_ref = getattr(pv_spec, "claim_ref", None) if pv_spec else None
            claim_ns = getattr(claim_ref, "namespace", None) if claim_ref else None
            claim_name = getattr(claim_ref, "name", None) if claim_ref else None
            if phase != "Bound" or not claim_ns or not claim_name:
                raise ValueError(
                    f"PersistentVolume '{pv_name}' must be Bound to a PersistentVolumeClaim to resize."
                )
            return self._resize_pvc_sync(
                core_v1=core_v1,
                storage_v1=storage_v1,
                namespace=claim_ns,
                pvc_name=claim_name,
                new_size_gib=new_size_gib,
                pv_name=pv_name,
            )

        return await asyncio.to_thread(_resize)

    async def resize_pvc(
        self, model: K8sCluster, namespace: str, pvc_name: str, new_size_gib: float
    ) -> dict[str, Any]:
        """Resize (increase only) a Bound PersistentVolumeClaim."""

        def _resize() -> dict[str, Any]:
            core_v1 = self._get_core_v1_client(model)
            storage_v1 = self._get_storage_v1_client(model)
            return self._resize_pvc_sync(
                core_v1=core_v1,
                storage_v1=storage_v1,
                namespace=namespace,
                pvc_name=pvc_name,
                new_size_gib=new_size_gib,
            )

        return await asyncio.to_thread(_resize)

    @staticmethod
    def _build_gpu_label_patch(gpu_vendor: str | None) -> dict[str, str | None]:
        """Build strategic-merge label patch for NVIDIA/AMD GPU provisioning labels."""
        if gpu_vendor == "nvidia":
            return {
                NVIDIA_GPU_LABEL: "true",
                AMD_GPU_LABEL: None,
                AMD_PCI_LABEL: None,
            }
        if gpu_vendor == "amd":
            return {
                AMD_GPU_LABEL: "true",
                AMD_PCI_LABEL: "true",
                NVIDIA_GPU_LABEL: None,
            }
        if gpu_vendor in (None, "", "none"):
            return {
                NVIDIA_GPU_LABEL: None,
                NVIDIA_PCI_LABEL: None,
                AMD_GPU_LABEL: None,
                AMD_PCI_LABEL: None,
            }
        raise ValueError(f"Unsupported GPU vendor '{gpu_vendor}'")

    async def update_node_labels(
        self,
        model: K8sCluster,
        node_name: str,
        set_labels: dict[str, str] | None = None,
        remove_labels: list[str] | None = None,
        roles: list[str] | None = None,
        gpu_vendor: Any = _UNSET,
    ) -> dict[str, Any]:
        """Update node labels, user-defined roles, and GPU provisioning labels on a K8s node."""
        patch_labels: dict[str, str | None] = {}

        for k, v in (set_labels or {}).items():
            validate_k8s_label_key(k)
            validate_k8s_label_value(v)
            if is_protected_node_label(k):
                raise ValueError(f"Label '{k}' is system-protected and cannot be modified")
            if k.startswith("node-role.kubernetes.io/"):
                role_part = k.split("node-role.kubernetes.io/", 1)[1]
                validate_role_name(role_part)
            patch_labels[k] = v

        for k in remove_labels or []:
            validate_k8s_label_key(k)
            if is_protected_node_label(k):
                raise ValueError(f"Label '{k}' is system-protected and cannot be removed")
            if k.startswith("node-role.kubernetes.io/"):
                role_part = k.split("node-role.kubernetes.io/", 1)[1]
                validate_role_name(role_part)
            patch_labels[k] = None

        validated_roles: list[str] | None = None
        if roles is not None:
            validated_roles = [validate_role_name(r) for r in roles]

        if gpu_vendor is not _UNSET:
            patch_labels.update(self._build_gpu_label_patch(gpu_vendor))

        def _patch():
            core_v1 = self._get_core_v1_client(model)
            if validated_roles is not None:
                node_obj = core_v1.read_node(name=node_name)
                raw = getattr(getattr(node_obj, "metadata", None), "labels", None)
                existing_labels = dict(raw) if isinstance(raw, dict) else {}
                existing_user_roles = {
                    k.split("node-role.kubernetes.io/", 1)[1]
                    for k in existing_labels
                    if k.startswith("node-role.kubernetes.io/")
                    and k.split("node-role.kubernetes.io/", 1)[1] not in PROTECTED_NODE_ROLES
                }
                desired_roles = set(validated_roles)
                for r in existing_user_roles - desired_roles:
                    patch_labels[f"node-role.kubernetes.io/{r}"] = None
                for r in desired_roles:
                    patch_labels[f"node-role.kubernetes.io/{r}"] = ""

            if patch_labels:
                core_v1.patch_node(
                    name=node_name,
                    body={"metadata": {"labels": patch_labels}},
                )

        await asyncio.to_thread(_patch)
        await self.poll_status(model)
        return {"status": "success", "node": node_name, "patched_labels": patch_labels}

    async def get_topology(self, model: K8sCluster) -> dict[str, Any]:
        """Return cluster rack hierarchy levels, user-defined roles, presets, and node assignments."""
        cfg = model.topology_config if isinstance(model.topology_config, dict) else {}
        levels = list(DEFAULT_TOPOLOGY_LEVELS)
        saved_roles = set(
            cfg["roles"] if "roles" in cfg and cfg["roles"] is not None else DEFAULT_NODE_ROLES
        )
        saved_presets = cfg.get("presets") if isinstance(cfg.get("presets"), list) else []
        presets: list[dict[str, str]] = []
        for entry in saved_presets:
            if isinstance(entry, dict):
                clean = {
                    lvl["name"]: str(entry[lvl["name"]]).strip()
                    for lvl in levels
                    if entry.get(lvl["name"])
                }
                if clean and clean not in presets:
                    presets.append(clean)

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == model.id
        )
        res = await self.session.exec(stmt)
        status_model = res.one_or_none()
        nodes_details = (
            list(status_model.nodes_details)
            if status_model and isinstance(status_model.nodes_details, list)
            else []
        )

        assignments: dict[str, dict[str, str]] = {}
        saved_assignments = cfg.get("assignments") or {}
        for host, vals in saved_assignments.items():
            if isinstance(vals, dict):
                assignments[host] = {k: v for k, v in vals.items() if v}

        for node in nodes_details:
            host = node.get("hostname")
            if not host:
                continue
            node_labels = node.get("labels") or {}
            node_topo = dict(assignments.get(host) or {})
            for lvl in levels:
                key = lvl.get("key")
                name = lvl.get("name")
                if key and name and node_labels.get(key):
                    live_val = node_labels[key]
                    saved_val = node_topo.get(name)
                    if not saved_val or sanitize_topology_label_value(saved_val) != live_val:
                        node_topo[name] = live_val
            if node_topo:
                assignments[host] = node_topo
            for r in node.get("roles") or []:
                if r not in PROTECTED_NODE_ROLES:
                    saved_roles.add(r)

        return {
            "levels": levels,
            "roles": sorted(saved_roles),
            "presets": presets,
            "assignments": assignments,
            "nodes": nodes_details,
        }

    async def update_topology(
        self,
        model: K8sCluster,
        roles: list[str] | None = None,
        presets: list[dict[str, str]] | None = None,
        assignments: dict[str, dict[str, str | None]] | None = None,
    ) -> dict[str, Any]:
        """Persist rack hierarchy roles/presets/assignments and patch topology labels onto K8s nodes."""
        cfg = dict(model.topology_config) if isinstance(model.topology_config, dict) else {}
        active_levels = list(DEFAULT_TOPOLOGY_LEVELS)

        if roles is not None:
            cfg["roles"] = sorted({validate_role_name(r) for r in roles})

        level_key_by_name = {lvl["name"]: lvl["key"] for lvl in active_levels}

        if presets is not None:
            clean_presets: list[dict[str, str]] = []
            for entry in presets:
                if not isinstance(entry, dict):
                    raise ValueError("Each topology preset must be an object of region/zone/rack")
                clean_entry: dict[str, str] = {}
                for tier_name in level_key_by_name:
                    raw_val = entry.get(tier_name)
                    if raw_val is None or str(raw_val).strip() == "":
                        continue
                    val = str(raw_val).strip()
                    validate_topology_value(val, allow_slash=(tier_name == "rack"))
                    clean_entry[tier_name] = val
                for unknown_key in entry:
                    if unknown_key not in level_key_by_name:
                        raise ValueError(f"Unknown topology level '{unknown_key}'")
                if not clean_entry:
                    raise ValueError("Topology preset must specify at least one of region, zone, or rack")
                if clean_entry not in clean_presets:
                    clean_presets.append(clean_entry)
            cfg["presets"] = clean_presets

        active_presets = cfg.get("presets") if isinstance(cfg.get("presets"), list) else []
        node_patches: dict[str, dict[str, str | None]] = {}

        if assignments is not None:
            stored_assignments = dict(cfg.get("assignments") or {})
            for hostname, tier_map in assignments.items():
                patch_map: dict[str, str | None] = {}
                clean_tiers = dict(stored_assignments.get(hostname) or {})
                candidate_entry: dict[str, str] = {}
                for tier_name, tier_val in tier_map.items():
                    if tier_name not in level_key_by_name:
                        raise ValueError(f"Unknown topology level '{tier_name}'")
                    k8s_key = level_key_by_name[tier_name]
                    if tier_val is None or tier_val == "":
                        patch_map[k8s_key] = None
                        clean_tiers.pop(tier_name, None)
                    else:
                        allow_slash = tier_name == "rack"
                        validate_topology_value(tier_val, allow_slash=allow_slash)
                        patch_map[k8s_key] = sanitize_topology_label_value(tier_val)
                        clean_tiers[tier_name] = tier_val
                        candidate_entry[tier_name] = tier_val
                if candidate_entry and active_presets and candidate_entry not in active_presets:
                    raise ValueError(
                        f"Topology combination {candidate_entry} is not in configured presets"
                    )
                stored_assignments[hostname] = clean_tiers
                if patch_map:
                    node_patches[hostname] = patch_map
            cfg["assignments"] = stored_assignments

        model.topology_config = cfg
        flag_modified(model, "topology_config")
        await self.session.flush()

        if node_patches:
            def _patch_all():
                core_v1 = self._get_core_v1_client(model)
                for hostname, patch_map in node_patches.items():
                    core_v1.patch_node(
                        name=hostname,
                        body={"metadata": {"labels": patch_map}},
                    )

            await asyncio.to_thread(_patch_all)
            await self.poll_status(model)

        return await self.get_topology(model)

    async def list_pods(
        self, model: K8sCluster, namespace: str | None = None
    ) -> dict[str, Any]:
        """List pods across the cluster with optional namespace filtering."""
        target_ns = namespace.strip() if namespace and namespace.strip() else None

        def _fetch() -> dict[str, Any]:
            core_v1 = self._get_core_v1_client(model)
            all_pods = core_v1.list_pod_for_all_namespaces()
            pod_items = getattr(all_pods, "items", None) or []

            ns_set: set[str] = set()
            pods: list[dict[str, Any]] = []
            for pod in pod_items:
                info = extract_pod_info(pod)
                pod_ns = info.get("namespace") or ""
                if pod_ns:
                    ns_set.add(pod_ns)
                if target_ns is None or pod_ns == target_ns:
                    pods.append(info)

            try:
                ns_resp = core_v1.list_namespace()
                for ns_obj in getattr(ns_resp, "items", None) or []:
                    ns_name = getattr(getattr(ns_obj, "metadata", None), "name", None)
                    if ns_name:
                        ns_set.add(ns_name)
            except ApiException as e:
                logger.debug(
                    f"Could not list namespaces for cluster '{model.name}': {e}"
                )

            pods.sort(key=lambda p: (p.get("namespace") or "", p.get("name") or ""))
            return {
                "pods": pods,
                "namespaces": sorted(ns_set),
            }

        return await asyncio.to_thread(_fetch)

    async def delete_pod(
        self, model: K8sCluster, namespace: str, pod_name: str
    ) -> dict[str, Any]:
        """Delete a pod in the specified cluster namespace."""
        if not namespace or not pod_name:
            raise ValueError("namespace and pod_name are required")

        def _delete() -> None:
            core_v1 = self._get_core_v1_client(model)
            core_v1.delete_namespaced_pod(name=pod_name, namespace=namespace)

        await asyncio.to_thread(_delete)
        return {"status": "deleted", "namespace": namespace, "name": pod_name}

    async def open_pod_log_stream(
        self,
        model: K8sCluster,
        namespace: str,
        pod_name: str,
        *,
        container: str | None = None,
        tail_lines: int = 500,
        follow: bool = True,
        timestamps: bool = False,
    ) -> Any:
        """Open a raw Kubernetes pod log stream before starting the HTTP response."""
        if not namespace or not pod_name:
            raise ValueError("namespace and pod_name are required")
        bounded_tail = max(1, min(int(tail_lines), 5000))

        core_v1 = self._get_core_v1_client(model)
        kwargs: dict[str, Any] = {
            "name": pod_name,
            "namespace": namespace,
            "follow": bool(follow),
            "tail_lines": bounded_tail,
            "timestamps": bool(timestamps),
            "_preload_content": False,
            "_request_timeout": (10, None) if follow else 30,
        }
        if container:
            kwargs["container"] = container

        return await asyncio.to_thread(core_v1.read_namespaced_pod_log, **kwargs)

    @staticmethod
    def _force_close_log_response(resp: Any) -> None:
        """Close a Kubernetes streaming response and abort its underlying socket if possible."""
        try:
            fp = getattr(resp, "_fp", None)
            if fp is not None:
                fp_inner = getattr(fp, "fp", None)
                raw = getattr(fp_inner, "raw", None)
                sock = getattr(raw, "_sock", None)
                if sock is not None and hasattr(sock, "shutdown"):
                    try:
                        sock.shutdown(2)
                    except OSError:
                        pass
        except Exception:
            pass
        try:
            if hasattr(resp, "close"):
                resp.close()
        except Exception:
            pass

    @staticmethod
    async def iter_pod_log_stream(
        resp: Any,
        *,
        is_disconnected: Any = None,
        disconnect_check_interval: float = 1.0,
    ) -> AsyncIterator[str]:
        """Asynchronously yield UTF-8 chunks from an opened Kubernetes log response."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | Exception | None] = asyncio.Queue(maxsize=128)
        stop_event = threading.Event()

        def _put(item: str | Exception | None) -> None:
            if stop_event.is_set() and item is not None:
                return
            try:
                asyncio.run_coroutine_threadsafe(queue.put(item), loop).result(timeout=2)
            except Exception:
                pass

        def _reader() -> None:
            """Read log chunks from the Kubernetes HTTP response stream."""
            try:
                if hasattr(resp, "stream"):
                    iterator = resp.stream(amt=4096, decode_content=True)
                elif hasattr(resp, "iter_content"):
                    iterator = resp.iter_content(chunk_size=4096)
                else:
                    raw_text = resp.read()
                    iterator = [raw_text] if raw_text else []

                for chunk in iterator:
                    if stop_event.is_set():
                        break
                    if not chunk:
                        continue
                    text = (
                        chunk.decode("utf-8", errors="replace")
                        if isinstance(chunk, (bytes, bytearray))
                        else str(chunk)
                    )
                    _put(text)
            except Exception as exc:
                if not stop_event.is_set():
                    logger.warning("Pod log stream reader error: %s", exc)
                    _put(exc)
            finally:
                _put(None)
                K8sClusterService._force_close_log_response(resp)

        thread = threading.Thread(target=_reader, daemon=True)
        thread.start()

        try:
            while True:
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=disconnect_check_interval
                    )
                except asyncio.TimeoutError:
                    if callable(is_disconnected) and await is_disconnected():
                        break
                    continue
                if item is None:
                    break
                if isinstance(item, Exception):
                    yield f"\n[log stream error: {item}]\n"
                    break
                yield item
        finally:
            stop_event.set()
            K8sClusterService._force_close_log_response(resp)

    async def stream_pod_logs(
        self,
        model: K8sCluster,
        namespace: str,
        pod_name: str,
        *,
        container: str | None = None,
        tail_lines: int = 500,
        follow: bool = True,
        timestamps: bool = False,
    ) -> AsyncIterator[str]:
        """Open and stream pod container logs asynchronously."""
        resp = await self.open_pod_log_stream(
            model,
            namespace,
            pod_name,
            container=container,
            tail_lines=tail_lines,
            follow=follow,
            timestamps=timestamps,
        )
        async for chunk in self.iter_pod_log_stream(resp):
            yield chunk

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            "description": {"order": 5, "column_span": 2},
            "environment": {
                "order": 8,
                "type": "select",
                "options": [
                    {"label": "Production", "value": "production"},
                    {"label": "Development", "value": "development"},
                    {"label": "Testing", "value": "testing"},
                    {"label": "Disaster Recovery", "value": "disaster_recovery"},
                ],
                "label": "Environment",
            },
            "stack_id": {
                "order": 9,
                "label": "Stack",
                "type": "relationship",
                "endpoint": "/api/v1/stacks",
                "field": "id",
            },
            "type": {
                "order": 10,
                "type": "select",
                "options": [
                    {"label": "In-Cluster", "value": "in-cluster"},
                    {"label": "Remote", "value": "remote"},
                ],
                "label": "K8S Cluster Type",
            },
            "default_ingress_domain": {
                "order": 10.5,
                "label": "Default Ingress Domain",
                "placeholder": "cluster.example.com (optional — falls back to sslip.io)",
                "column_span": 2,
            },
            "kubeconfig": {
                "order": 11,
                "type": "textarea",
                "column_span": 2,
                "label": "Kubeconfig",
            },
        }
