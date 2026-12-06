# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import time
import uuid

import httpx
from kubernetes import client as k8s_client, config as k8s_config
import pytest


E2E_BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:18080")
E2E_ADMIN_USER = os.environ.get("E2E_ADMIN_USER", "e2eadmin")
E2E_ADMIN_PASS = os.environ.get("E2E_ADMIN_PASS", "E2eSuperSecret!123")
E2E_ADMIN_EMAIL = os.environ.get("E2E_ADMIN_EMAIL", "e2eadmin@example.com")


@dataclass
class ClusterCapabilities:
    """Detected CRDs and readiness of the linked Kubernetes cluster."""

    kubeconfig_raw: str
    has_argocd: bool
    has_cnpg: bool
    has_cert_manager: bool


def _resolve_kubeconfig_path() -> Path:
    """Resolve the active kubeconfig path from KUBECONFIG or ~/.kube/config."""
    env_path = os.environ.get("KUBECONFIG", "").split(":")[0].strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".kube" / "config"


@pytest.fixture(scope="session")
def k8s_preflight() -> ClusterCapabilities:
    """Verify connectivity to the linked kubectl cluster and detect installed CRDs."""
    kubeconfig_path = _resolve_kubeconfig_path()
    if not kubeconfig_path.is_file():
        pytest.skip(f"No kubeconfig found at {kubeconfig_path}")

    k8s_config.load_kube_config(config_file=str(kubeconfig_path))
    v1 = k8s_client.CoreV1Api()
    ext_v1 = k8s_client.ApiextensionsV1Api()

    nodes = v1.list_node()
    assert len(nodes.items) >= 1, "Linked Kubernetes cluster has no nodes"

    crd_names = {crd.metadata.name for crd in ext_v1.list_custom_resource_definition().items}
    return ClusterCapabilities(
        kubeconfig_raw=kubeconfig_path.read_text(encoding="utf-8"),
        has_argocd="applications.argoproj.io" in crd_names,
        has_cnpg="clusters.postgresql.cnpg.io" in crd_names,
        has_cert_manager="certificates.cert-manager.io" in crd_names,
    )


@pytest.fixture(scope="session")
def api_client() -> httpx.Client:
    """Return an authenticated httpx.Client against the live Tier 2 Citadel API."""
    with httpx.Client(base_url=f"{E2E_BASE_URL}/api/v1", timeout=30.0) as client:
        resp = client.post(
            "/auth/login",
            json={
                "username": E2E_ADMIN_USER,
                "password": E2E_ADMIN_PASS,
                "email": E2E_ADMIN_EMAIL,
            },
        )
        assert resp.status_code == 200, f"Login failed: {resp.status_code} {resp.text}"
        token = resp.json()["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})
        yield client


@pytest.fixture(scope="module")
def e2e_run_id() -> str:
    """Generate a unique short run identifier for namespace/resource isolation."""
    return uuid.uuid4().hex[:8]


@pytest.fixture(scope="module")
def e2e_cluster_and_project(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_run_id: str,
):
    """Register an isolated K8sCluster + Project for this run and clean up in finally."""
    cluster_name = f"citadel-e2e-cls-{e2e_run_id}"
    project_name = f"citadel-e2e-{e2e_run_id}"

    cluster_resp = api_client.post(
        "/k8s_clusters",
        json={
            "name": cluster_name,
            "title": f"E2E Cluster {e2e_run_id}",
            "type": "remote",
            "environment": "testing",
            "kubeconfig": k8s_preflight.kubeconfig_raw,
        },
    )
    assert cluster_resp.status_code == 200, cluster_resp.text
    cluster_id = cluster_resp.json()["data"]["id"]

    project_resp = api_client.post(
        "/projects",
        json={
            "name": project_name,
            "title": f"E2E Project {e2e_run_id}",
            "description": "Automated Tier 3 E2E test project",
            "k8s_cluster_id": cluster_id,
            "ingress_domain": f"e2e-{e2e_run_id}.example.invalid",
        },
    )
    assert project_resp.status_code == 200, project_resp.text
    project_id = project_resp.json()["data"]["id"]

    try:
        yield {
            "run_id": e2e_run_id,
            "cluster_id": cluster_id,
            "cluster_name": cluster_name,
            "project_id": project_id,
            "project_name": project_name,
        }
    finally:
        # Best-effort API cleanup
        api_client.delete(f"/projects/{project_id}")
        api_client.delete(f"/k8s_clusters/{cluster_id}")
        # Ensure no leaked namespaces remain on the linked cluster
        subprocess.run(
            ["kubectl", "delete", "ns", project_name, "--ignore-not-found=true", "--wait=false"],
            check=False,
        )


def poll_until(predicate, timeout: int = 180, interval: int = 3, desc: str = "condition"):
    """Poll predicate() until truthy or raise TimeoutError."""
    deadline = time.monotonic() + timeout
    last_val = None
    while time.monotonic() < deadline:
        last_val = predicate()
        if last_val:
            return last_val
        time.sleep(interval)
    raise TimeoutError(f"Timed out after {timeout}s waiting for {desc}; last={last_val!r}")
