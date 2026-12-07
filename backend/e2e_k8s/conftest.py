# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from dataclasses import dataclass
import os
from pathlib import Path
import signal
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
E2E_TEST_TIMEOUT = int(os.environ.get("E2E_TEST_TIMEOUT", "900"))
E2E_DEPLOY_TIMEOUT_OVERRIDE = int(os.environ.get("E2E_DEPLOY_TIMEOUT", "0"))
E2E_DECOMMISSION_TIMEOUT = int(os.environ.get("E2E_DECOMMISSION_TIMEOUT", "360"))
E2E_POD_READY_GRACE_SECONDS = int(os.environ.get("E2E_POD_READY_GRACE_SECONDS", "60"))


@pytest.fixture(autouse=True)
def _hard_test_timeout(request: pytest.FixtureRequest):
    """Enforce a hard wall-clock timeout per test so no Tier 3 test can hang indefinitely."""
    timeout_sec = E2E_TEST_TIMEOUT
    if timeout_sec <= 0 or not hasattr(signal, "SIGALRM"):
        yield
        return

    def _on_timeout(_signum, _frame):
        raise TimeoutError(
            f"Test {request.node.nodeid} exceeded hard wall-clock limit of {timeout_sec}s"
        )

    prev_handler = signal.signal(signal.SIGALRM, _on_timeout)
    signal.alarm(timeout_sec)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prev_handler)


@dataclass
class ClusterCapabilities:
    """Detected CRDs and readiness of the linked Kubernetes cluster."""

    kubeconfig_raw: str
    has_argocd: bool
    has_cnpg: bool
    has_cert_manager: bool
    has_strimzi: bool
    has_doris: bool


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
        has_strimzi="kafkas.kafka.strimzi.io" in crd_names,
        has_doris="dorisclusters.doris.selectdb.com" in crd_names,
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

    stacks_resp = api_client.get("/stacks")
    stack_id = None
    if stacks_resp.status_code == 200:
        stacks = stacks_resp.json().get("data") or []
        if stacks:
            stack_id = stacks[0]["id"]

    project_payload = {
        "name": project_name,
        "title": f"E2E Project {e2e_run_id}",
        "description": "Automated Tier 3 E2E test project",
        "k8s_cluster_id": cluster_id,
        "ingress_domain": f"e2e-{e2e_run_id}.example.invalid",
    }
    if stack_id is not None:
        project_payload["stack_id"] = stack_id

    project_resp = api_client.post("/projects", json=project_payload)
    assert project_resp.status_code == 200, project_resp.text
    project_id = project_resp.json()["data"]["id"]

    def _project_synced():
        st_resp = api_client.get(f"/projects/{project_id}/_state")
        if st_resp.status_code != 200:
            return None
        state = unwrap_state(st_resp)
        sync_state = state.get("sync_state") or {}
        if sync_state.get("status") == "completed":
            return state
        if sync_state.get("status") == "error":
            raise AssertionError(f"Project {project_name} integrations sync failed: {sync_state!r}")
        return None

    poll_until(_project_synced, timeout=90, interval=2, desc=f"project {project_name} integrations sync")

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


@pytest.fixture(scope="module")
def e2e_s3_storage(api_client: httpx.Client, e2e_run_id: str):
    """Create an S3Storage record pointing to SeaweedFS (or E2E_S3_ENDPOINT) and clean up."""
    s3_name = f"e2e-s3-{e2e_run_id}"
    resp = api_client.post(
        "/s3_storages",
        json={
            "name": s3_name,
            "title": f"E2E S3 {e2e_run_id}",
            "region": "us-east-1",
            "access_key": os.environ.get("E2E_S3_ACCESS_KEY", "e2e-access-key"),
            "secret_key": os.environ.get("E2E_S3_SECRET_KEY", "e2e-secret-key"),
            "endpoint_url": os.environ.get("E2E_S3_ENDPOINT", "http://seaweedfs:8333"),
            "verify_ssl": False,
        },
    )
    assert resp.status_code == 200, resp.text
    s3_id = resp.json()["data"]["id"]
    try:
        yield s3_id
    finally:
        api_client.delete(f"/s3_storages/{s3_id}")


@pytest.fixture(scope="module")
def e2e_git_repo(api_client: httpx.Client, e2e_run_id: str):
    """Create a GitRepo record pointing to a reachable public repo (or E2E_GIT_REPO_URL) and clean up."""
    repo_name = f"e2e-git-{e2e_run_id}"
    resp = api_client.post(
        "/git_repos",
        json={
            "name": repo_name,
            "title": f"E2E Git {e2e_run_id}",
            "url": os.environ.get(
                "E2E_GIT_REPO_URL", "https://github.com/octocat/Hello-World.git"
            ),
        },
    )
    assert resp.status_code == 200, resp.text
    repo_id = resp.json()["data"]["id"]
    try:
        yield repo_id
    finally:
        api_client.delete(f"/git_repos/{repo_id}")


def unwrap_state(resp: httpx.Response) -> dict:
    """Extract state dictionary from /_state response regardless of data envelope."""
    payload = resp.json()
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    return payload if isinstance(payload, dict) else {}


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


def decommission_and_delete_service(
    api_client: httpx.Client,
    route_prefix: str,
    resource_id: int,
    resource_name: str,
    timeout: int = E2E_DECOMMISSION_TIMEOUT,
):
    """Decommission a platform service, wait for offline state, and delete its record."""
    decomm_resp = api_client.post(
        f"{route_prefix}/{resource_id}/_decommission",
        headers={"X-RESOURCE-NAME": resource_name},
    )
    assert decomm_resp.status_code == 200, decomm_resp.text

    def _is_decommissioned():
        r = api_client.get(f"{route_prefix}/{resource_id}/_state")
        if r.status_code == 404:
            return True
        state = unwrap_state(r)
        return (
            not state
            or state.get("active") is False
            or state.get("status") in ("offline", None)
        )

    poll_until(
        _is_decommissioned,
        timeout=timeout,
        interval=5,
        desc=f"{route_prefix}/{resource_id} decommission",
    )
    del_resp = api_client.delete(f"{route_prefix}/{resource_id}")
    assert del_resp.status_code in (200, 204, 404), del_resp.text


def check_pods_ready(namespace: str, name_prefixes: list[str]) -> tuple[bool, list[str]]:
    """Return (all_ready, summaries) for pods matching each prefix in namespace."""
    v1 = k8s_client.CoreV1Api()
    pods = v1.list_namespaced_pod(namespace=namespace).items
    summaries: list[str] = []
    all_prefixes_ready = True

    for prefix in name_prefixes:
        matching = [
            p for p in pods
            if p.metadata.name.startswith(prefix)
            and (p.status.phase or "") != "Succeeded"
        ]
        if not matching:
            all_prefixes_ready = False
            continue
        for pod in matching:
            phase = pod.status.phase or "Unknown"
            c_statuses = pod.status.container_statuses or []
            ready = bool(c_statuses) and all(cs.ready for cs in c_statuses)
            detail = ""
            if phase != "Running" or not ready:
                for cs in (pod.status.init_container_statuses or []) + c_statuses:
                    waiting = getattr(getattr(cs, "state", None), "waiting", None)
                    if waiting and waiting.reason:
                        detail = f", waiting={waiting.reason}"
                        break
                if not detail:
                    for cond in pod.status.conditions or []:
                        if cond.type == "PodScheduled" and cond.status == "False":
                            detail = f", unschedulable={cond.message or cond.reason}"
                            break
            summaries.append(f"{pod.metadata.name}(phase={phase}, ready={ready}{detail})")
            if phase != "Running" or not ready:
                all_prefixes_ready = False

    return all_prefixes_ready and bool(summaries), summaries


def deploy_and_verify_service(
    api_client: httpx.Client,
    route_prefix: str,
    payload: dict,
    namespace: str | None = None,
    deploy_timeout: int = 300,
    decommission_timeout: int = E2E_DECOMMISSION_TIMEOUT,
    check_overview: bool = True,
    post_online_hook=None,
):
    """Create, deploy, poll online, verify overview, and decommission/delete a platform service."""
    effective_deploy_timeout = E2E_DEPLOY_TIMEOUT_OVERRIDE or deploy_timeout
    create_resp = api_client.post(route_prefix, json=payload)
    assert create_resp.status_code == 200, create_resp.text
    resource_id = create_resp.json()["data"]["id"]
    resource_name = payload["name"]
    last_state: dict = {}
    pods_ready_since: float | None = None

    try:
        deploy_resp = api_client.post(f"{route_prefix}/{resource_id}/_deploy")
        assert deploy_resp.status_code == 200, deploy_resp.text

        def _is_online():
            nonlocal pods_ready_since
            r = api_client.get(f"{route_prefix}/{resource_id}/_state")
            if r.status_code == 200:
                state = unwrap_state(r)
                last_state.clear()
                last_state.update(state)
                if state.get("status") == "online":
                    return state

            if namespace:
                pods_ready, pod_summaries = check_pods_ready(namespace, [resource_name])
                if pods_ready:
                    if pods_ready_since is None:
                        pods_ready_since = time.monotonic()
                    elif time.monotonic() - pods_ready_since >= E2E_POD_READY_GRACE_SECONDS:
                        raise AssertionError(
                            f"All pods for {route_prefix} ({resource_name}) are Running & Ready "
                            f"in {namespace} ({pod_summaries}), but Citadel /_state has not "
                            f"reported online after {E2E_POD_READY_GRACE_SECONDS}s: "
                            f"last_state={last_state!r}"
                        )
                else:
                    pods_ready_since = None
            return None

        try:
            poll_until(
                _is_online,
                timeout=effective_deploy_timeout,
                interval=5,
                desc=f"{route_prefix} ({resource_name}) online",
            )
        except TimeoutError as exc:
            raise TimeoutError(f"{exc}; last_state={last_state!r}") from exc

        if check_overview:
            overview_resp = api_client.get(f"{route_prefix}/{resource_id}/_overview")
            assert overview_resp.status_code == 200, overview_resp.text

        if post_online_hook is not None:
            post_online_hook(resource_id)
    finally:
        decommission_and_delete_service(
            api_client,
            route_prefix,
            resource_id,
            resource_name,
            timeout=decommission_timeout,
        )
