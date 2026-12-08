# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
import json
import logging
import tempfile
from typing import Any

from kubernetes import client, config
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.project.model import Project

logger = logging.getLogger(__name__)

PROBE_SERVICE_NAME = "citadel-probe"
PROBE_SERVICE_PORT = 8080
PROBE_TOKEN_SECRET_NAME = "citadel-probe-token"


class ProbeClientError(RuntimeError):
    """Raised when communicating with the in-cluster citadel-probe agent fails."""


async def resolve_project_cluster_namespace(
    session: AsyncSession, project_id: int
) -> tuple[K8sCluster, str]:
    """Resolve the K8sCluster and Kubernetes namespace for a given project ID."""
    res_proj = await session.exec(select(Project).where(Project.id == project_id))
    project = res_proj.first()
    if not project:
        raise ProbeClientError(f"Project with id {project_id} not found")
    if not project.k8s_cluster_id:
        raise ProbeClientError(f"Project '{project.name}' is not bound to a Kubernetes cluster")

    res_cluster = await session.exec(
        select(K8sCluster).where(K8sCluster.id == project.k8s_cluster_id)
    )
    cluster = res_cluster.first()
    if not cluster:
        raise ProbeClientError(f"Kubernetes cluster {project.k8s_cluster_id} not found")

    namespace = project.k8s_namespace or project.name
    return cluster, namespace


def _build_k8s_client(cluster: K8sCluster) -> tuple[client.ApiClient, client.CoreV1Api]:
    """Construct a Kubernetes ApiClient and CoreV1Api from a K8sCluster record."""
    conf = client.Configuration()
    if cluster.type == K8sClusterType.IN_CLUSTER:
        config.load_incluster_config(client_configuration=conf)
    else:
        if not cluster.kubeconfig:
            raise ProbeClientError(f"Cluster '{cluster.name}' has no kubeconfig")
        with tempfile.NamedTemporaryFile(mode="w") as kf:
            kf.write(cluster.kubeconfig)
            kf.flush()
            config.load_kube_config(config_file=kf.name, client_configuration=conf)

    conf.request_timeout = 15
    api_client = client.ApiClient(conf)
    return api_client, client.CoreV1Api(api_client)


def _read_probe_token(core_v1: client.CoreV1Api, namespace: str) -> str | None:
    """Read the bearer token from the project's citadel-probe-token Secret if present."""
    try:
        secret = core_v1.read_namespaced_secret(
            name=PROBE_TOKEN_SECRET_NAME, namespace=namespace
        )
        raw = (secret.data or {}).get("token")
        if raw:
            return base64.b64decode(raw).decode("utf-8").strip()
    except Exception as exc:
        logger.warning(
            f"Could not read probe token secret '{PROBE_TOKEN_SECRET_NAME}' in '{namespace}': {exc}"
        )
    return None


def _call_probe_sync(
    cluster: K8sCluster,
    namespace: str,
    method: str,
    subpath: str,
    body: dict[str, Any] | None = None,
    timeout_secs: int = 15,
    token: str | None = None,
) -> dict[str, Any]:
    """Synchronously invoke a citadel-probe endpoint via the K8s API Server service proxy."""
    api_client, core_v1 = _build_k8s_client(cluster)
    resolved_token = token if token is not None else _read_probe_token(core_v1, namespace)

    clean_subpath = subpath.lstrip("/")
    proxy_path = (
        f"/api/v1/namespaces/{namespace}/services/"
        f"{PROBE_SERVICE_NAME}:{PROBE_SERVICE_PORT}/proxy/{clean_subpath}"
    )

    headers: dict[str, str] = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if resolved_token:
        headers["X-Probe-Token"] = resolved_token

    try:
        resp = api_client.call_api(
            proxy_path,
            method,
            header_params=headers,
            body=body,
            response_type="object",
            auth_settings=["BearerToken"],
            _return_http_data_only=True,
            _request_timeout=timeout_secs,
        )
    except Exception as exc:
        raise ProbeClientError(
            f"Failed to reach citadel-probe in namespace '{namespace}': {exc}"
        ) from exc

    if isinstance(resp, dict):
        return resp
    if isinstance(resp, str):
        try:
            return json.loads(resp)
        except json.JSONDecodeError as exc:
            raise ProbeClientError(f"Invalid JSON from citadel-probe: {exc}") from exc
    return {"status": "error", "message": f"Unexpected response type from citadel-probe: {type(resp)}"}


async def probe_smtp(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run an SMTP connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/smtp", payload, 15, token
    )


async def probe_ldap(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run an LDAP connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/ldap", payload, 15, token
    )


async def probe_tcp(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run a TCP/TLS connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/tcp", payload, 15, token
    )


async def probe_http(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run an HTTP/HTTPS connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/http", payload, 15, token
    )


async def probe_s3(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run an authenticated S3 connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/s3", payload, 15, token
    )


async def probe_db(
    cluster: K8sCluster,
    namespace: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Run a database connectivity probe via the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "POST", "/api/v1/probe/db", payload, 15, token
    )


async def get_probe_status(
    cluster: K8sCluster,
    namespace: str,
    token: str | None = None,
) -> dict[str, Any]:
    """Fetch cached watched-target status from the project's in-cluster citadel-probe pod."""
    return await asyncio.to_thread(
        _call_probe_sync, cluster, namespace, "GET", "/api/v1/status", None, 10, token
    )
