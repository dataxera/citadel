# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import httpx
from kubernetes import client as k8s_client
import pytest

from .conftest import ClusterCapabilities, poll_until


def _unwrap_state(resp: httpx.Response) -> dict:
    """Extract state dictionary from /_state response regardless of data envelope."""
    payload = resp.json()
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    return payload if isinstance(payload, dict) else {}


def test_k8s_cluster_real_celery_poll(
    api_client: httpx.Client,
    e2e_cluster_and_project: dict,
):
    """Verify real Celery worker polls the linked Kubernetes cluster and updates status."""
    cluster_id = e2e_cluster_and_project["cluster_id"]

    refresh_resp = api_client.post(f"/k8s_clusters/{cluster_id}/_refresh")
    assert refresh_resp.status_code == 200, refresh_resp.text

    def _is_online():
        resp = api_client.get(f"/k8s_clusters/{cluster_id}/_state")
        assert resp.status_code == 200, resp.text
        status_info = _unwrap_state(resp)
        if status_info.get("status") == "online" and status_info.get("node_count", 0) >= 1:
            return status_info
        return None

    status_info = poll_until(_is_online, timeout=90, interval=3, desc="k8s_cluster online status")
    assert status_info.get("k8s_version"), "Expected non-empty k8s_version from real cluster"


def test_custom_app_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy, verify, restart, and decommission a lightweight custom_app on the linked cluster."""
    if not k8s_preflight.has_argocd:
        pytest.skip("Linked cluster does not have ArgoCD (applications.argoproj.io) installed")

    project_id = e2e_cluster_and_project["project_id"]
    run_id = e2e_cluster_and_project["run_id"]
    app_name = f"e2e-nginx-{run_id}"

    create_resp = api_client.post(
        "/platform/custom-app",
        json={
            "project_id": project_id,
            "name": app_name,
            "title": f"E2E Custom App {run_id}",
            "container_url": "nginx:alpine",
            "http_port": 80,
            "replicas": 1,
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    app_id = create_resp.json()["data"]["id"]

    try:
        deploy_resp = api_client.post(f"/platform/custom-app/{app_id}/_deploy")
        assert deploy_resp.status_code == 200, deploy_resp.text

        def _is_online():
            r = api_client.get(f"/platform/custom-app/{app_id}/_state")
            if r.status_code != 200:
                return None
            state = _unwrap_state(r)
            if state.get("status") == "online":
                return state
            return None

        poll_until(_is_online, timeout=240, interval=5, desc="custom_app online")

        overview_resp = api_client.get(f"/platform/custom-app/{app_id}/_overview")
        assert overview_resp.status_code == 200, overview_resp.text

        restart_resp = api_client.post(
            f"/platform/custom-app/{app_id}/_actions",
            json={"action": "restart_service"},
        )
        assert restart_resp.status_code == 200, restart_resp.text
    finally:
        decomm_resp = api_client.post(
            f"/platform/custom-app/{app_id}/_decommission",
            headers={"X-RESOURCE-NAME": app_name},
        )
        assert decomm_resp.status_code == 200, decomm_resp.text

        def _is_decommissioned():
            r = api_client.get(f"/platform/custom-app/{app_id}/_state")
            if r.status_code == 404:
                return True
            state = _unwrap_state(r)
            return (
                not state
                or state.get("active") is False
                or state.get("status") in ("offline", None)
            )

        poll_until(_is_decommissioned, timeout=180, interval=5, desc="custom_app decommission")
        api_client.delete(f"/platform/custom-app/{app_id}")


def test_pgsql_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission a minimal pgsql instance when CloudNativePG CRD is installed."""
    if not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")

    project_id = e2e_cluster_and_project["project_id"]
    run_id = e2e_cluster_and_project["run_id"]
    pg_name = f"e2e-pg-{run_id}"

    create_resp = api_client.post(
        "/platform/pgsql",
        json={
            "project_id": project_id,
            "name": pg_name,
            "title": f"E2E Postgres {run_id}",
            "instances": 1,
            "storage_size": "1Gi",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    pg_id = create_resp.json()["data"]["id"]

    try:
        deploy_resp = api_client.post(f"/platform/pgsql/{pg_id}/_deploy")
        assert deploy_resp.status_code == 200, deploy_resp.text

        def _is_online():
            r = api_client.get(f"/platform/pgsql/{pg_id}/_state")
            if r.status_code != 200:
                return None
            state = _unwrap_state(r)
            if state.get("status") == "online":
                return state
            return None

        poll_until(_is_online, timeout=300, interval=5, desc="pgsql online")

        v1 = k8s_client.CoreV1Api()
        pods = v1.list_namespaced_pod(namespace=e2e_cluster_and_project["project_name"])
        assert any(pg_name in p.metadata.name for p in pods.items)
    finally:
        decomm_resp = api_client.post(
            f"/platform/pgsql/{pg_id}/_decommission",
            headers={"X-RESOURCE-NAME": pg_name},
        )
        assert decomm_resp.status_code == 200, decomm_resp.text

        def _is_decommissioned():
            r = api_client.get(f"/platform/pgsql/{pg_id}/_state")
            if r.status_code == 404:
                return True
            state = _unwrap_state(r)
            return (
                not state
                or state.get("active") is False
                or state.get("status") in ("offline", None)
            )

        poll_until(_is_decommissioned, timeout=180, interval=5, desc="pgsql decommission")
        api_client.delete(f"/platform/pgsql/{pg_id}")
