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

    stacks_resp = api_client.get("/stacks")
    stack_id = None
    if stacks_resp.status_code == 200:
        stacks = stacks_resp.json().get("data") or []
        if stacks:
            stack_id = stacks[0]["id"]

    cluster_payload = {
        "name": cluster_name,
        "title": f"E2E Cluster {e2e_run_id}",
        "type": "remote",
        "environment": "testing",
        "kubeconfig": k8s_preflight.kubeconfig_raw,
    }
    if stack_id is not None:
        cluster_payload["stack_id"] = stack_id

    cluster_resp = api_client.post("/k8s_clusters", json=cluster_payload)
    assert cluster_resp.status_code == 200, cluster_resp.text
    cluster_id = cluster_resp.json()["data"]["id"]

    def _cluster_online():
        st_resp = api_client.get(f"/k8s_clusters/{cluster_id}/_state")
        if st_resp.status_code != 200:
            return None
        state = unwrap_state(st_resp)
        if state.get("status") == "online":
            return state
        return None

    poll_until(_cluster_online, timeout=60, interval=2, desc=f"cluster {cluster_name} online")

    project_payload = {
        "name": project_name,
        "title": f"E2E Project {e2e_run_id}",
        "description": "Automated Tier 3 E2E test project",
        "k8s_cluster_id": cluster_id,
        "ingress_domain": f"e2e-{e2e_run_id}.example.invalid",
    }

    project_resp = api_client.post("/projects", json=project_payload)
    assert project_resp.status_code == 200, project_resp.text
    project_id = project_resp.json()["data"]["id"]

    sync_triggered = False

    def _project_synced():
        nonlocal sync_triggered
        st_resp = api_client.get(f"/projects/{project_id}/_state")
        if st_resp.status_code != 200:
            return None
        state = unwrap_state(st_resp)
        sync_state = state.get("sync_state") or {}
        if sync_state.get("status") == "completed":
            return state
        if sync_state.get("status") == "error":
            raise AssertionError(f"Project {project_name} integrations sync failed: {sync_state!r}")
        if not sync_state.get("status") and not sync_triggered:
            sync_triggered = True
            api_client.post(
                f"/projects/{project_id}/_actions",
                json={"action": "sync_project_integrations"},
            )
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
        # Decommission project integrations (removes citadel-probe, RBAC, secrets, etc.)
        decom_resp = api_client.post(
            f"/projects/{project_id}/_decommission",
            headers={"X-RESOURCE-NAME": project_name},
            json={"force": False},
            timeout=120.0,
        )
        if decom_resp.status_code != 200:
            api_client.post(
                f"/projects/{project_id}/_decommission",
                headers={"X-RESOURCE-NAME": project_name},
                json={"force": True},
                timeout=120.0,
            )
        api_client.delete(
            f"/projects/{project_id}",
            headers={"X-RESOURCE-NAME": project_name},
        )
        api_client.delete(
            f"/k8s_clusters/{cluster_id}",
            headers={"X-RESOURCE-NAME": cluster_name},
        )
        # Ensure no leaked namespaces or probe pods remain on the linked cluster
        subprocess.run(
            [
                "kubectl",
                "delete",
                "ns",
                project_name,
                "--ignore-not-found=true",
                "--wait=true",
                "--timeout=120s",
            ],
            check=False,
        )


def _wait_for_pod_prefix_ready(namespace: str, prefix: str, timeout: int = 90) -> None:
    """Wait until at least one pod with prefix in namespace is Running and Ready."""
    poll_until(
        lambda: check_pods_ready(namespace, [prefix])[0],
        timeout=timeout,
        interval=2,
        desc=f"in-cluster dependency {namespace}/{prefix} ready",
    )


def _delete_k8s_dep(namespace: str, name: str) -> None:
    """Best-effort deletion of a Deployment and Service in namespace."""
    apps_v1 = k8s_client.AppsV1Api()
    core_v1 = k8s_client.CoreV1Api()
    for fn, args in (
        (apps_v1.delete_namespaced_deployment, (name, namespace)),
        (core_v1.delete_namespaced_service, (name, namespace)),
    ):
        try:
            fn(*args)
        except k8s_client.exceptions.ApiException:
            pass


@pytest.fixture(scope="module")
def e2e_s3_storage(
    api_client: httpx.Client,
    e2e_cluster_and_project: dict,
    e2e_run_id: str,
):
    """Deploy an in-cluster SeaweedFS S3 service, register S3Storage, and delete both on teardown."""
    namespace = e2e_cluster_and_project["project_name"]
    dep_name = "e2e-s3"
    endpoint_override = os.environ.get("E2E_S3_ENDPOINT")

    if not endpoint_override:
        apps_v1 = k8s_client.AppsV1Api()
        core_v1 = k8s_client.CoreV1Api()
        labels = {"app": dep_name}
        apps_v1.create_namespaced_deployment(
            namespace=namespace,
            body=k8s_client.V1Deployment(
                metadata=k8s_client.V1ObjectMeta(name=dep_name, labels=labels),
                spec=k8s_client.V1DeploymentSpec(
                    replicas=1,
                    selector=k8s_client.V1LabelSelector(match_labels=labels),
                    template=k8s_client.V1PodTemplateSpec(
                        metadata=k8s_client.V1ObjectMeta(labels=labels),
                        spec=k8s_client.V1PodSpec(
                            containers=[
                                k8s_client.V1Container(
                                    name="seaweedfs",
                                    image="chrislusf/seaweedfs:3.80",
                                    args=["server", "-dir=/tmp", "-s3", "-s3.port=8333"],
                                    ports=[k8s_client.V1ContainerPort(container_port=8333)],
                                    readiness_probe=k8s_client.V1Probe(
                                        tcp_socket=k8s_client.V1TCPSocketAction(port=8333),
                                        initial_delay_seconds=2,
                                        period_seconds=2,
                                    ),
                                )
                            ]
                        ),
                    ),
                ),
            ),
        )
        core_v1.create_namespaced_service(
            namespace=namespace,
            body=k8s_client.V1Service(
                metadata=k8s_client.V1ObjectMeta(name=dep_name, labels=labels),
                spec=k8s_client.V1ServiceSpec(
                    selector=labels,
                    ports=[k8s_client.V1ServicePort(port=8333, target_port=8333)],
                ),
            ),
        )
        _wait_for_pod_prefix_ready(namespace, dep_name)
        endpoint_url = f"http://{dep_name}.{namespace}.svc.cluster.local:8333"
    else:
        endpoint_url = endpoint_override

    s3_name = f"e2e-s3-{e2e_run_id}"
    resp = api_client.post(
        "/s3_storages",
        json={
            "name": s3_name,
            "title": f"E2E S3 {e2e_run_id}",
            "region": "us-east-1",
            "access_key": os.environ.get("E2E_S3_ACCESS_KEY", "e2e-access-key"),
            "secret_key": os.environ.get("E2E_S3_SECRET_KEY", "e2e-secret-key"),
            "endpoint_url": endpoint_url,
            "verify_ssl": False,
        },
    )
    assert resp.status_code == 200, resp.text
    s3_id = resp.json()["data"]["id"]
    try:
        yield s3_id
    finally:
        api_client.delete(f"/s3_storages/{s3_id}")
        if not endpoint_override:
            _delete_k8s_dep(namespace, dep_name)


@pytest.fixture(scope="module")
def e2e_git_repo(
    api_client: httpx.Client,
    e2e_cluster_and_project: dict,
    e2e_run_id: str,
):
    """Deploy an in-cluster Gitea Smart-HTTP Git server with e2e/dags.git and delete on teardown."""
    namespace = e2e_cluster_and_project["project_name"]
    dep_name = "e2e-git"
    git_url_override = os.environ.get("E2E_GIT_REPO_URL")

    if not git_url_override:
        apps_v1 = k8s_client.AppsV1Api()
        core_v1 = k8s_client.CoreV1Api()
        labels = {"app": dep_name}
        startup_script = (
            "set -e; "
            "/usr/local/bin/docker-entrypoint.sh & "
            "GITEA_PID=$!; "
            "until wget -qO- http://127.0.0.1:3000/api/v1/version >/dev/null 2>&1; do sleep 1; done; "
            "gitea admin user create --admin --username e2e --password e2epassword123 --email e2e@example.com --must-change-password=false || true; "
            "wget -qO- --header='Content-Type: application/json' "
            "--post-data='{\"name\":\"dags\",\"auto_init\":true,\"default_branch\":\"main\",\"private\":false}' "
            "http://e2e:e2epassword123@127.0.0.1:3000/api/v1/user/repos >/dev/null 2>&1 || true; "
            "wait $GITEA_PID"
        )
        apps_v1.create_namespaced_deployment(
            namespace=namespace,
            body=k8s_client.V1Deployment(
                metadata=k8s_client.V1ObjectMeta(name=dep_name, labels=labels),
                spec=k8s_client.V1DeploymentSpec(
                    replicas=1,
                    selector=k8s_client.V1LabelSelector(match_labels=labels),
                    template=k8s_client.V1PodTemplateSpec(
                        metadata=k8s_client.V1ObjectMeta(labels=labels),
                        spec=k8s_client.V1PodSpec(
                            containers=[
                                k8s_client.V1Container(
                                    name="gitea",
                                    image="gitea/gitea:1.22-rootless",
                                    command=["sh", "-c", startup_script],
                                    env=[
                                        k8s_client.V1EnvVar(
                                            name="GITEA__security__INSTALL_LOCK", value="true"
                                        ),
                                        k8s_client.V1EnvVar(
                                            name="GITEA__database__DB_TYPE", value="sqlite3"
                                        ),
                                        k8s_client.V1EnvVar(
                                            name="GITEA__server__HTTP_PORT", value="3000"
                                        ),
                                    ],
                                    ports=[k8s_client.V1ContainerPort(container_port=3000)],
                                    readiness_probe=k8s_client.V1Probe(
                                        http_get=k8s_client.V1HTTPGetAction(
                                            path="/api/v1/repos/e2e/dags", port=3000
                                        ),
                                        initial_delay_seconds=3,
                                        period_seconds=2,
                                    ),
                                )
                            ],
                        ),
                    ),
                ),
            ),
        )
        core_v1.create_namespaced_service(
            namespace=namespace,
            body=k8s_client.V1Service(
                metadata=k8s_client.V1ObjectMeta(name=dep_name, labels=labels),
                spec=k8s_client.V1ServiceSpec(
                    selector=labels,
                    ports=[k8s_client.V1ServicePort(port=3000, target_port=3000)],
                ),
            ),
        )
        _wait_for_pod_prefix_ready(namespace, dep_name, timeout=120)
        git_url = f"http://{dep_name}.{namespace}.svc.cluster.local:3000/e2e/dags.git"
    else:
        git_url = git_url_override

    repo_name = f"e2e-git-{e2e_run_id}"
    resp = api_client.post(
        "/git_repos",
        json={
            "name": repo_name,
            "title": f"E2E Git {e2e_run_id}",
            "url": git_url,
        },
    )
    assert resp.status_code == 200, resp.text
    repo_id = resp.json()["data"]["id"]
    try:
        yield repo_id
    finally:
        api_client.delete(f"/git_repos/{repo_id}")
        if not git_url_override:
            _delete_k8s_dep(namespace, dep_name)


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
    del_resp = api_client.delete(
        f"{route_prefix}/{resource_id}",
        headers={"X-RESOURCE-NAME": resource_name},
    )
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
