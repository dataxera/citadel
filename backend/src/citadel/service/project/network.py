# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Helpers for project Kubernetes NetworkPolicy rendering, validation, and Cilium ClusterMesh checks."""

import asyncio
import logging
import os
import re
import tempfile
from typing import Any

from kubernetes import client, config as k8s_config
from kubernetes.client.exceptions import ApiException

from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType

logger = logging.getLogger(__name__)

NETWORK_POLICY_NAME = "citadel-project-network-isolation"
ALLOWED_PROTOCOLS: tuple[str, ...] = ("ANY", "TCP", "UDP", "SCTP")

DEFAULT_SYSTEM_NAMESPACES: tuple[str, ...] = (
    "envoy-gateway-system",
    "monitoring",
    "kube-system",
    "argocd",
    "cert-manager",
    "cnpg-system",
    "doris",
    "fdb-operator",
    "kafka",
    "nifikop",
)

DNS_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
MAX_NAMESPACE_LEN = 63


def validate_namespace_name(namespace: str) -> str:
    """Validate and normalize a Kubernetes namespace name as an RFC 1123 DNS label."""
    value = (namespace or "").strip().lower()
    if not value:
        raise ValueError("Namespace name is required.")
    if len(value) > MAX_NAMESPACE_LEN:
        raise ValueError(
            f"Namespace name '{value}' cannot exceed {MAX_NAMESPACE_LEN} characters."
        )
    if not DNS_LABEL_RE.match(value):
        raise ValueError(
            f"Namespace name '{value}' must be a valid DNS label "
            "(lowercase alphanumeric characters or '-', starting and ending with alphanumeric)."
        )
    return value


def validate_protocol(protocol: str | None) -> str:
    """Validate and normalize a NetworkPolicy protocol string."""
    value = (protocol or "ANY").strip().upper()
    if value not in ALLOWED_PROTOCOLS:
        allowed = ", ".join(ALLOWED_PROTOCOLS)
        raise ValueError(f"Invalid protocol '{protocol}'. Allowed values: {allowed}.")
    return value


def validate_port(port: int | None) -> int | None:
    """Validate an optional TCP/UDP/SCTP port number."""
    if port is None:
        return None
    if isinstance(port, bool) or not isinstance(port, int) or port < 1 or port > 65535:
        raise ValueError("Port must be an integer between 1 and 65535.")
    return port


def expand_rules_for_manifest(rules: list[Any]) -> list[dict[str, Any]]:
    """Convert enabled ProjectNetworkRule records into Jinja2-ready manifest entries.

    When a rule specifies a port with protocol ``ANY``, expands to both TCP and UDP
    so the resulting Kubernetes NetworkPolicyPort list is valid.
    """
    expanded: list[dict[str, Any]] = []
    for rule in rules:
        if not getattr(rule, "enabled", True):
            continue
        proto = (getattr(rule, "protocol", "ANY") or "ANY").upper()
        port = getattr(rule, "port", None)
        ports: list[dict[str, Any]] = []
        if port is not None:
            if proto == "ANY":
                ports = [
                    {"protocol": "TCP", "port": port},
                    {"protocol": "UDP", "port": port},
                ]
            else:
                ports = [{"protocol": proto, "port": port}]
        expanded.append(
            {
                "source_namespace": rule.source_namespace,
                "description": (getattr(rule, "description", "") or "").strip(),
                "ports": ports,
            }
        )
    return expanded


def _build_core_v1_client(cluster: K8sCluster) -> client.CoreV1Api:
    """Instantiate a Kubernetes CoreV1Api client for a cluster with a short timeout."""
    conf = client.Configuration()
    if cluster.type == K8sClusterType.IN_CLUSTER:
        k8s_config.load_incluster_config(client_configuration=conf)
        conf.request_timeout = 5
        return client.CoreV1Api(client.ApiClient(conf))
    if not cluster.kubeconfig:
        raise ValueError(f"Cluster '{cluster.name}' has no kubeconfig configured.")
    temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
    try:
        temp_kf.write(cluster.kubeconfig)
        temp_kf.flush()
        temp_kf.close()
        k8s_config.load_kube_config(config_file=temp_kf.name, client_configuration=conf)
    finally:
        try:
            os.unlink(temp_kf.name)
        except Exception:
            pass
    conf.request_timeout = 5
    return client.CoreV1Api(client.ApiClient(conf))


def _read_cilium_mesh_info(core_v1: client.CoreV1Api) -> dict[str, Any]:
    """Read Cilium ClusterMesh identity and peered remote cluster names from kube-system."""
    info: dict[str, Any] = {
        "has_cilium_config": False,
        "cluster_name": None,
        "cluster_id": None,
        "has_clustermesh_secret": False,
        "peer_names": set(),
    }
    try:
        cm = core_v1.read_namespaced_config_map(
            name="cilium-config", namespace="kube-system"
        )
        data = cm.data or {}
        info["has_cilium_config"] = True
        info["cluster_name"] = data.get("cluster-name") or None
        info["cluster_id"] = data.get("cluster-id") or None
    except ApiException as exc:
        if exc.status != 404:
            raise

    try:
        secret = core_v1.read_namespaced_secret(
            name="cilium-clustermesh", namespace="kube-system"
        )
        data = secret.data or {}
        info["has_clustermesh_secret"] = True
        info["peer_names"] = set(data.keys())
    except ApiException as exc:
        if exc.status != 404:
            raise

    return info


async def check_cilium_clustermesh_connectivity(
    current_cluster: K8sCluster,
    source_cluster: K8sCluster,
) -> dict[str, Any]:
    """Check whether two Kubernetes clusters are peered in the same Cilium ClusterMesh.

    Returns a dict with keys:
    - ``connected``: ``True`` if confirmed peered, ``False`` if confirmed not peered,
      or ``None`` if connectivity could not be verified (e.g., unreachable cluster/RBAC).
    - ``reason``: Human-readable explanation.
    - ``current_mesh_name``: Cilium ``cluster-name`` of ``current_cluster`` (if found).
    - ``source_mesh_name``: Cilium ``cluster-name`` of ``source_cluster`` (if found).
    """
    if current_cluster.id == source_cluster.id:
        return {
            "connected": True,
            "reason": "Same Kubernetes cluster.",
            "current_mesh_name": current_cluster.name,
            "source_mesh_name": source_cluster.name,
        }

    def _check() -> dict[str, Any]:
        try:
            current_v1 = _build_core_v1_client(current_cluster)
            source_v1 = _build_core_v1_client(source_cluster)
            current_info = _read_cilium_mesh_info(current_v1)
            source_info = _read_cilium_mesh_info(source_v1)
        except Exception as exc:
            logger.warning(
                "Could not verify Cilium ClusterMesh connectivity between '%s' and '%s': %s",
                current_cluster.name,
                source_cluster.name,
                exc,
            )
            return {
                "connected": None,
                "reason": (
                    f"Could not verify Cilium ClusterMesh connectivity between "
                    f"'{current_cluster.name}' and '{source_cluster.name}': {exc}"
                ),
                "current_mesh_name": None,
                "source_mesh_name": None,
            }

        cur_name = current_info["cluster_name"]
        src_name = source_info["cluster_name"]

        if not current_info["has_cilium_config"] or not source_info["has_cilium_config"]:
            missing = []
            if not current_info["has_cilium_config"]:
                missing.append(current_cluster.name)
            if not source_info["has_cilium_config"]:
                missing.append(source_cluster.name)
            return {
                "connected": False,
                "reason": (
                    "Cilium is not detected (ConfigMap 'kube-system/cilium-config' missing) "
                    f"on cluster(s): {', '.join(missing)}. Cross-cluster namespace whitelisting "
                    "requires Cilium ClusterMesh."
                ),
                "current_mesh_name": cur_name,
                "source_mesh_name": src_name,
            }

        cur_peers = current_info["peer_names"]
        src_peers = source_info["peer_names"]

        in_current_mesh = bool(src_name and src_name in cur_peers)
        in_source_mesh = bool(cur_name and cur_name in src_peers)

        if in_current_mesh and in_source_mesh:
            return {
                "connected": True,
                "reason": (
                    f"Clusters '{current_cluster.name}' ({cur_name}) and "
                    f"'{source_cluster.name}' ({src_name}) are connected via Cilium ClusterMesh."
                ),
                "current_mesh_name": cur_name,
                "source_mesh_name": src_name,
            }

        if in_current_mesh or in_source_mesh:
            return {
                "connected": True,
                "reason": (
                    f"Cilium ClusterMesh peering detected between '{current_cluster.name}' "
                    f"({cur_name or 'unknown'}) and '{source_cluster.name}' "
                    f"({src_name or 'unknown'})."
                ),
                "current_mesh_name": cur_name,
                "source_mesh_name": src_name,
            }

        return {
            "connected": False,
            "reason": (
                f"Cluster '{source_cluster.name}' (Cilium cluster-name: '{src_name or 'unset'}') "
                f"is not in the same Cilium ClusterMesh as '{current_cluster.name}' "
                f"(Cilium cluster-name: '{cur_name or 'unset'}')."
            ),
            "current_mesh_name": cur_name,
            "source_mesh_name": src_name,
        }

    return await asyncio.to_thread(_check)


def _build_networking_v1_client(cluster: K8sCluster) -> client.NetworkingV1Api:
    """Instantiate a Kubernetes NetworkingV1Api client for a cluster."""
    conf = client.Configuration()
    if cluster.type == K8sClusterType.IN_CLUSTER:
        k8s_config.load_incluster_config(client_configuration=conf)
        conf.request_timeout = 10
        return client.NetworkingV1Api(client.ApiClient(conf))
    if not cluster.kubeconfig:
        raise ValueError(f"Cluster '{cluster.name}' has no kubeconfig configured.")
    temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
    try:
        temp_kf.write(cluster.kubeconfig)
        temp_kf.flush()
        temp_kf.close()
        k8s_config.load_kube_config(config_file=temp_kf.name, client_configuration=conf)
    finally:
        try:
            os.unlink(temp_kf.name)
        except Exception:
            pass
    conf.request_timeout = 10
    return client.NetworkingV1Api(client.ApiClient(conf))


async def read_live_network_policy_status(
    cluster: K8sCluster, namespace: str
) -> dict[str, Any]:
    """Check whether the project isolation NetworkPolicy exists on the cluster."""

    def _read() -> dict[str, Any]:
        try:
            net_v1 = _build_networking_v1_client(cluster)
            np = net_v1.read_namespaced_network_policy(
                name=NETWORK_POLICY_NAME, namespace=namespace
            )
            return {
                "status": "online",
                "message": f"NetworkPolicy '{NETWORK_POLICY_NAME}' applied in '{namespace}'",
                "name": getattr(getattr(np, "metadata", None), "name", NETWORK_POLICY_NAME),
            }
        except ApiException as exc:
            if exc.status == 404:
                return {
                    "status": "offline",
                    "message": f"NetworkPolicy '{NETWORK_POLICY_NAME}' not found in '{namespace}'",
                }
            return {
                "status": "error",
                "message": f"Failed to check NetworkPolicy: {exc.reason or exc}",
            }
        except Exception as exc:
            return {
                "status": "error",
                "message": f"Failed to check NetworkPolicy: {exc}",
            }

    return await asyncio.to_thread(_read)


async def delete_network_policy_from_cluster(
    cluster: K8sCluster, namespace: str
) -> None:
    """Delete the project isolation NetworkPolicy from the cluster if it exists."""

    def _delete() -> None:
        net_v1 = _build_networking_v1_client(cluster)
        try:
            net_v1.delete_namespaced_network_policy(
                name=NETWORK_POLICY_NAME, namespace=namespace
            )
        except ApiException as exc:
            if exc.status != 404:
                raise

    await asyncio.to_thread(_delete)
