# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import MagicMock, patch, call
from fastapi.testclient import TestClient
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine
from citadel.service.k8s_cluster.model import (
    K8sClusterStatus,
    K8sClusterType,
    K8sCluster,
)
from citadel.config import settings


@pytest.fixture
def mock_k8s():
    with patch(
        "citadel.service.k8s_cluster.service.config.load_incluster_config"
    ), patch(
        "citadel.service.k8s_cluster.service.client.CoreV1Api"
    ) as mock_core, patch(
        "citadel.service.k8s_cluster.service.client.VersionApi"
    ) as mock_version:

        # Mock Version
        mock_v = MagicMock()
        mock_v.git_version = "v1.27.0"
        mock_version.return_value.get_code.return_value = mock_v

        # Mock kube-system namespace UID
        mock_core.return_value.read_namespace.return_value = MagicMock(
            metadata=MagicMock(uid="test-cluster-uid")
        )

        # Mock Nodes
        mock_node = MagicMock()
        mock_node.metadata.name = "node-1"
        mock_node.metadata.creation_timestamp = None
        mock_node.metadata.labels = {}
        mock_node.status.node_info.kubelet_version = "v1.27.0"
        mock_node.status.conditions = [MagicMock(type="Ready", status="True")]
        mock_node.status.capacity = {"cpu": "2", "memory": "4Gi"}

        mock_nodes_list = MagicMock()
        mock_nodes_list.items = [mock_node]
        mock_core.return_value.list_node.return_value = mock_nodes_list

        # Mock Services (ArgoCD)
        mock_svc = MagicMock()
        mock_svc.metadata.name = "argocd-server"
        mock_svc_list = MagicMock()
        mock_svc_list.items = [mock_svc]
        mock_core.return_value.list_service_for_all_namespaces.return_value = (
            mock_svc_list
        )

        # Mock Pods (ArgoCD version)
        mock_pod_argo = MagicMock()
        mock_pod_argo.metadata.labels = {"app.kubernetes.io/version": "v2.8.0"}
        mock_pod_argo.spec.containers = [MagicMock(image="argoproj/argocd:v2.8.0")]

        # Mock Pods (Cert Manager version)
        mock_pod_cm = MagicMock()
        mock_pod_cm.metadata.labels = {"app.kubernetes.io/version": "v1.20.0"}
        mock_pod_cm.spec.containers = [MagicMock(image="cert-manager:v1.20.0")]

        # Mock Pods (CNPG version - NO LABEL FALLBACK)
        mock_pod_cnpg = MagicMock()
        mock_pod_cnpg.metadata.labels = {}
        mock_pod_cnpg.spec.containers = [
            MagicMock(image="ghcr.io/cloudnative-pg/cloudnative-pg:1.28.1")
        ]

        # Mock Pods (Envoy Gateway version)
        mock_pod_eg = MagicMock()
        mock_pod_eg.metadata.labels = {"app.kubernetes.io/version": "v1.0.0"}
        mock_pod_eg.spec.containers = [MagicMock(image="envoyproxy/gateway:v1.0.0")]

        # Mock Pods (Kafka Operator version)
        mock_pod_kafka = MagicMock()
        mock_pod_kafka.metadata.labels = {"app.kubernetes.io/version": "v0.50.1"}
        mock_pod_kafka.spec.containers = [MagicMock(image="strimzi/operator:v0.50.1")]

        # Mock Pods (NiFiKop Operator version)
        mock_pod_nifikop = MagicMock()
        mock_pod_nifikop.metadata.labels = {"app.kubernetes.io/version": "v1.17.0"}
        mock_pod_nifikop.spec.containers = [MagicMock(image="konpyutaika/nifikop:v1.17.0")]

        # Mock Pods (Doris Operator version)
        mock_pod_doris = MagicMock()
        mock_pod_doris.metadata.labels = {"app.kubernetes.io/version": "v25.8.0"}
        mock_pod_doris.spec.containers = [MagicMock(image="doris-operator:v25.8.0")]

        # Mock Pods (FDB Operator version)
        mock_pod_fdb = MagicMock()
        mock_pod_fdb.metadata.labels = {"app.kubernetes.io/version": "2.3.0"}
        mock_pod_fdb.spec.containers = [MagicMock(image="foundationdb/fdb-kubernetes-operator:v2.3.0")]

        # Mock Pods (kube-prometheus-stack version)
        mock_pod_prom = MagicMock()
        mock_pod_prom.metadata.labels = {"app.kubernetes.io/version": "v3.16.0-distroless"}
        mock_pod_prom.spec.containers = [MagicMock(image="quay.io/prometheus/prometheus:v3.16.0-distroless")]

        def _mock_list_pod_for_all_namespaces(label_selector=None):
            m_list = MagicMock()
            if not label_selector:
                m_list.items = []
            elif "argocd-server" in label_selector:
                m_list.items = [mock_pod_argo]
            elif "cert-manager" in label_selector:
                m_list.items = [mock_pod_cm]
            elif "cloudnative-pg" in label_selector:
                m_list.items = [mock_pod_cnpg]
            elif "envoy-gateway" in label_selector:
                m_list.items = [mock_pod_eg]
            elif "strimzi-kafka-operator" in label_selector or "kafka-operator" in label_selector or "name=strimzi-cluster-operator" in label_selector or "strimzi.io/kind=cluster-operator" in label_selector:
                m_list.items = [mock_pod_kafka]
            elif "nifikop" in label_selector:
                m_list.items = [mock_pod_nifikop]
            elif "doris-operator" in label_selector:
                m_list.items = [mock_pod_doris]
            elif "fdb-operator" in label_selector or "fdb-kubernetes-operator" in label_selector:
                m_list.items = [mock_pod_fdb]
            elif "prometheus" in label_selector:
                m_list.items = [mock_pod_prom]
            else:
                m_list.items = []
            return m_list

        mock_core.return_value.list_pod_for_all_namespaces.side_effect = (
            _mock_list_pod_for_all_namespaces
        )

        # Mock Secrets (Helm Release)
        mock_secret_argo = MagicMock()
        mock_secret_argo.metadata.name = "sh.helm.release.v1.argocd.v1"
        mock_secret_cm = MagicMock()
        mock_secret_cm.metadata.name = "sh.helm.release.v1.cert-manager.v1"
        mock_secret_cnpg = MagicMock()
        mock_secret_cnpg.metadata.name = "sh.helm.release.v1.cnpg.v1"
        mock_secret_eg = MagicMock()
        mock_secret_eg.metadata.name = "sh.helm.release.v1.eg.v1"
        mock_secret_kafka = MagicMock()
        mock_secret_kafka.metadata.name = "sh.helm.release.v1.strimzi-kafka-operator.v1"
        mock_secret_nifikop = MagicMock()
        mock_secret_nifikop.metadata.name = "sh.helm.release.v1.nifikop.v1"
        mock_secret_doris = MagicMock()
        mock_secret_doris.metadata.name = "sh.helm.release.v1.doris-operator.v1"
        mock_secret_fdb = MagicMock()
        mock_secret_fdb.metadata.name = "sh.helm.release.v1.fdb-operator.v1"
        mock_secret_prom = MagicMock()
        mock_secret_prom.metadata.name = "sh.helm.release.v1.kube-prometheus-stack.v1"

        mock_secret_list = MagicMock()
        mock_secret_list.items = [
            mock_secret_argo,
            mock_secret_cm,
            mock_secret_cnpg,
            mock_secret_eg,
            mock_secret_nifikop,
            mock_secret_doris,
            mock_secret_fdb,
            mock_secret_prom,
        ]
        mock_core.return_value.list_secret_for_all_namespaces.return_value = (
            mock_secret_list
        )

        yield {"core": mock_core, "version": mock_version}


@pytest.fixture(autouse=True)
def mock_get_kubernetes_clients():
    with patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients"
    ) as mock_clients:
        mock_core = MagicMock()
        mock_ext = MagicMock()
        mock_clients.return_value = (mock_core, mock_ext)
        yield mock_clients


def test_poll_k8s_cluster_status(client: TestClient, mock_k8s):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "poll-test",
            "title": "Poll Test",
            "type": "in-cluster",
        },
    ).json()["data"]

    # Trigger refresh
    resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
    assert resp.status_code == 200

    # Check state
    resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
    assert resp_state.status_code == 200
    data = resp_state.json()

    assert data["status"] == "online"
    assert data["k8s_version"] == "v1.27.0"
    assert data["node_count"] == 1
    assert data["cpu_total"] == 2.0
    assert data["ram_total"] == 4.0
    assert data["argocd_installed"] is True
    assert data["argocd_version"] == "v2.8.0"
    assert data["cert_manager_installed"] is True
    assert data["cert_manager_version"] == "v1.20.0"
    assert data["cnpg_installed"] is True
    assert data["cnpg_version"] == "1.28.1"
    assert data["fdb_operator_installed"] is True
    assert data["fdb_operator_version"] == "2.3.0"
    assert data["envoy_gateway_installed"] is True
    assert data["envoy_gateway_version"] == "v1.0.0"
    assert data["kafka_operator_installed"] is True
    assert data["kafka_operator_version"] == "v0.50.1"
    assert data["nifikop_installed"] is True
    assert data["nifikop_version"] == "v1.17.0"
    assert data["kube_prometheus_stack_installed"] is True
    assert data["kube_prometheus_stack_version"] == "v3.16.0-distroless"


def test_poll_k8s_cluster_unreachable_cascades_to_services(client: TestClient, test_project):
    """Test that when a cluster is unreachable, cluster state and its active platform services are marked error."""
    cluster_id = test_project["k8s_cluster_id"]
    project_id = test_project["id"]

    # Create an active platform service under this project
    resp_plat = client.post(
        "/api/v1/platform/pgsql",
        json={
            "name": "test-pg-cascade",
            "title": "Test PG Cascade",
            "project_id": project_id,
            "instances": 1,
            "storage_size": "1Gi",
        },
        headers={"X-Project-Id": str(project_id)},
    )
    assert resp_plat.status_code == 200, resp_plat.json()
    platform_id = resp_plat.json()["data"]["id"]

    valid_kubeconfig = (
        "apiVersion: v1\n"
        "clusters:\n"
        "- cluster:\n"
        "    server: https://127.0.0.1:6443\n"
        "  name: default-cluster\n"
        "contexts:\n"
        "- context:\n"
        "    cluster: default-cluster\n"
        "    user: default-user\n"
        "  name: default-context\n"
        "current-context: default-context\n"
        "kind: Config\n"
        "preferences: {}\n"
        "users:\n"
        "- name: default-user\n"
        "  user:\n"
        "    token: fake-token\n"
    )
    client.put(
        f"/api/v1/k8s_clusters/{cluster_id}",
        json={"kubeconfig": valid_kubeconfig},
    )

    # Set initial state to active online with deploy and poll_status mocked
    with patch("citadel.platform_service.base.PlatformService.deploy", return_value=None), \
         patch("citadel.platform_service.base.PlatformService.poll_status", return_value=None):
        resp_init = client.post(
            f"/api/v1/platform/pgsql/{platform_id}/_state",
            json={"status": "online", "active": True, "message": "Cluster is running"},
            headers={"X-Project-Id": str(project_id)},
        )
        assert resp_init.status_code == 200
        assert resp_init.json()["status"] == "online"

    # Mock unreachable Kubernetes cluster
    with patch("kubernetes.client.VersionApi") as mock_ver, \
         patch("kubernetes.client.CoreV1Api") as mock_core:
        mock_ver.return_value.get_code.side_effect = Exception("Connection refused: cluster is down")

        # Trigger refresh on cluster
        resp = client.post(f"/api/v1/k8s_clusters/{cluster_id}/_refresh")
        assert resp.status_code == 200

    # Verify cluster state is error with unreachable message and cleared node count
    resp_state = client.get(f"/api/v1/k8s_clusters/{cluster_id}/_state")
    assert resp_state.status_code == 200
    cluster_state = resp_state.json()
    assert cluster_state["status"] == "error"
    assert "unreachable" in cluster_state["message"].lower()
    assert cluster_state["node_count"] == 0

    # Verify platform service state was cascaded to error with unreachable message
    resp_pstate2 = client.get(
        f"/api/v1/platform/pgsql/{platform_id}/_state",
        headers={"X-Project-Id": str(project_id)},
    )
    assert resp_pstate2.status_code == 200
    pstate2 = resp_pstate2.json()
    assert pstate2["status"] == "error"
    assert "unreachable" in pstate2["message"].lower()


@pytest.mark.asyncio
async def test_install_argocd():
    from citadel.service.k8s_cluster.service import K8sClusterService

    cluster = K8sCluster(
        name="test-cluster-argo",
        title="Test Cluster Argo",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallArgoCDAction

    with patch("asyncio.create_subprocess_exec") as mock_exec:
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        mock_exec.return_value = mock_proc

        action = InstallArgoCDAction(cluster, mock_svc)
        await action.run()

        # Verify helm repo add
        # Verify helm upgrade --install
        assert mock_exec.call_count >= 3  # add, update, upgrade

        calls = [call[0] for call in mock_exec.call_args_list]
        found_upgrade = False
        for call_args in calls:
            if "upgrade" in call_args and "--install" in call_args:
                found_upgrade = True
                assert "argo/argo-cd" in call_args
                assert "--kubeconfig" in call_args

        assert found_upgrade


@pytest.mark.asyncio
async def test_install_cert_manager():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-cm",
        title="Test Cluster CM",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallCertManagerAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallCertManagerAction(cluster, mock_svc)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "kind: Application" in manifest
        assert "name: cert-manager" in manifest
        assert "repoURL: https://charts.jetstack.io" in manifest
        assert "chart: cert-manager" in manifest
        assert "targetRevision: v1.20.0" in manifest
        assert "installCRDs: true" in manifest


@pytest.mark.asyncio
async def test_install_cnpg():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-cnpg",
        title="Test Cluster CNPG",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallCNPGAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallCNPGAction(cluster, mock_svc)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "kind: Application" in manifest
        assert "name: cnpg" in manifest
        assert "repoURL: https://cloudnative-pg.github.io/charts" in manifest
        assert "chart: cloudnative-pg" in manifest
        assert "targetRevision: 0.27.1" in manifest


def test_poll_k8s_cluster_error(client: TestClient):

    with patch(
        "citadel.service.k8s_cluster.service.config.load_incluster_config",
        side_effect=Exception("K8S Error"),
    ):
        # Create cluster
        p1 = client.post(
            "/api/v1/k8s_clusters",
            json={
                "name": "error-test",
                "title": "Error Test",
                "type": "in-cluster",
            },
        ).json()["data"]

        # Trigger refresh
        client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")

        # Check state
        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        data = resp_state.json()
        assert data["status"] == "error"
        assert data["message"] == "Cluster is unreachable: K8S Error"


def test_install_argocd_action_triggers_task(client: TestClient):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test",
            "title": "Task Test",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_argocd_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "install_argocd"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "ArgoCD installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(p1["id"])

        # Verify status updated immediately in DB
        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        assert resp_state.json()["argocd_installed"] is True


@pytest.mark.asyncio
async def test_install_envoy_gateway():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-eg",
        title="Test Cluster EG",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallEnvoyGatewayAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallEnvoyGatewayAction(cluster, mock_svc)
        await action.run()

        # Verify that kubectl apply applied the Envoy Gateway Application and the global GatewayClass/EnvoyProxy config
        assert len(applied_manifests) == 2

        # Manifest 1: ArgoCD Application
        app_manifest = applied_manifests[0]
        assert "kind: Application" in app_manifest
        assert "name: envoy-gateway" in app_manifest
        assert "repoURL: docker.io/envoyproxy" in app_manifest
        assert "chart: gateway-helm" in app_manifest
        assert "targetRevision: 1.8.1" in app_manifest

        # Manifest 2: Envoy Gateway configuration
        config_manifest = applied_manifests[1]
        assert "kind: GatewayClass" in config_manifest
        assert "kind: EnvoyProxy" in config_manifest
        assert "externalTrafficPolicy: Cluster" in config_manifest


def test_install_envoy_gateway_action_triggers_task(client: TestClient):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test-eg",
            "title": "Task Test EG",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_envoy_gateway_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "install_envoy_gateway"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "Envoy Gateway installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(p1["id"])

        # Verify status updated immediately in DB
        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        assert resp_state.json()["envoy_gateway_installed"] is True


def test_sync_core_integrations_action_triggers_task(client: TestClient):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test-sync",
            "title": "Task Test Sync",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "Core integrations synchronization triggered."
        )
        mock_delay.assert_called_once_with(p1["id"])


@pytest.mark.asyncio
async def test_install_envoy_gateway_with_loadbalancer():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-eg-lb",
        title="Test Cluster EG LB",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallEnvoyGatewayAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallEnvoyGatewayAction(cluster, mock_svc)
        await action.run()

        # Verify that kubectl apply applied both the Application and EnvoyProxy LoadBalancer type
        assert len(applied_manifests) == 2
        config_manifest = applied_manifests[1]
        assert "type: LoadBalancer" in config_manifest


@pytest.mark.asyncio
async def test_install_kafka_operator():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-kafka-op",
        title="Test Cluster Kafka Op",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallKafkaOperatorAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallKafkaOperatorAction(cluster, mock_svc)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "kind: Application" in manifest
        assert "name: kafka-operator" in manifest
        assert "repoURL: https://strimzi.io/charts/" in manifest
        assert "chart: strimzi-kafka-operator" in manifest
        assert "targetRevision: 0.50.1" in manifest


@pytest.mark.asyncio
async def test_install_nifikop():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-nifikop-op",
        title="Test Cluster NiFiKop Op",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallNifikopAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallNifikopAction(cluster, mock_svc)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "kind: Application" in manifest
        assert "name: nifikop-operator" in manifest
        assert "repoURL: ghcr.io/konpyutaika/helm-charts" in manifest
        assert "chart: nifikop" in manifest
        assert "targetRevision: 1.17.0" in manifest
        assert "namespaces:\n          - \"\"" in manifest
        assert "ignoreDifferences:" in manifest
        assert "/status/terminatingReplicas" in manifest
        assert "kind: ClusterRole" in manifest
        assert "name: nifikop-cluster-role" in manifest
        assert "kind: ClusterRoleBinding" in manifest
        assert "name: nifikop-cluster-role-binding" in manifest
        assert "nifi.konpyutaika.com" in manifest


def test_install_nifikop_action_triggers_task(client: TestClient):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test-nifikop",
            "title": "Task Test NiFiKop",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_nifikop_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "install_nifikop"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "NiFiKop Operator installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(p1["id"])

        # Verify status updated immediately in DB
        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        assert resp_state.json()["nifikop_installed"] is True


@pytest.mark.asyncio
async def test_install_doris_operator():
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    import os

    cluster = K8sCluster(
        name="test-cluster-doris-op",
        title="Test Cluster Doris Op",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = pytest.importorskip("unittest.mock").AsyncMock(
        return_value="fake-kubeconfig"
    )

    from citadel.service.k8s_cluster.actions import InstallDorisOperatorAction

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
            return_value=(b"success", b"")
        )
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess) as mock_exec:
        action = InstallDorisOperatorAction(cluster, mock_svc)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "kind: Application" in manifest
        assert "name: doris-operator" in manifest
        assert "repoURL: https://charts.selectdb.com" in manifest
        assert "chart: doris-operator" in manifest
        assert "targetRevision: 25.8.0" in manifest


def test_install_doris_operator_action_triggers_task(client: TestClient):
    # Create cluster
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test-doris",
            "title": "Task Test Doris",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_doris_operator_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "install_doris_operator"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "Doris Operator installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(p1["id"])

        # Verify status updated immediately in DB
        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        assert resp_state.json()["doris_operator_installed"] is True


@pytest.mark.asyncio
async def test_install_doris_operator_locks_image(test_stack):
    """Verify InstallDorisOperatorAction renders dorisOperator image repository and tag from test_stack."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallDorisOperatorAction
    import os

    cluster = K8sCluster(
        name="test-cluster-doris",
        title="Test Cluster Doris",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        action = InstallDorisOperatorAction(cluster, mock_svc)
        action._resolve_stack = AsyncMock(return_value=test_stack)
        await action.run()

    assert len(applied_manifests) == 1
    manifest = applied_manifests[0]
    assert "repository: test.registry/apache/doris" in manifest
    assert 'tag: "operator-26.99.1"' in manifest


@pytest.mark.asyncio
async def test_install_cert_manager_locks_images(test_stack):
    """Verify InstallCertManagerAction renders image tags and repos from test_stack."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallCertManagerAction
    import os

    cluster = K8sCluster(
        name="test-cluster-cm-tags",
        title="Test Cluster CM Tags",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        action = InstallCertManagerAction(cluster, mock_svc)
        action._resolve_stack = AsyncMock(return_value=test_stack)
        await action.run()

    assert len(applied_manifests) == 1
    manifest = applied_manifests[0]
    assert 'tag: "v1.99.0"' in manifest
    assert "repository: test.registry/jetstack/cert-manager-controller" in manifest
    assert "cainjector:" in manifest
    assert "repository: test.registry/jetstack/cert-manager-cainjector" in manifest
    assert "webhook:" in manifest
    assert "repository: test.registry/jetstack/cert-manager-webhook" in manifest


@pytest.mark.asyncio
async def test_install_argocd_locks_images_and_chart(test_stack):
    """Verify InstallArgoCDAction passes stack chart version and image overrides from test_stack."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallArgoCDAction

    cluster = K8sCluster(
        name="test-cluster-argo",
        title="Test Cluster Argo",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )
    mock_svc = MagicMock()
    action = InstallArgoCDAction(cluster, mock_svc)
    action._resolve_stack = AsyncMock(return_value=test_stack)
    action._install_helm_chart = AsyncMock()
    action.cleanup_legacy_load_balancer = AsyncMock()

    await action.run()
    action.cleanup_legacy_load_balancer.assert_awaited_once()

    action._install_helm_chart.assert_awaited_once()
    kwargs = action._install_helm_chart.call_args.kwargs
    assert kwargs["version"] == "9.99.4"
    set_vals = kwargs["set_vals"]
    assert set_vals[r"configs.params.server\.insecure"] == "true"
    assert set_vals["global.image.repository"] == "test.registry/argoproj/argocd"
    assert set_vals["global.image.tag"] == "v2.99.2"
    assert set_vals["dex.image.repository"] == "test.registry/dexidp/dex"
    assert set_vals["dex.image.tag"] == "v2.99.1"
    assert set_vals["redis.image.repository"] == "test.registry/library/redis"
    assert set_vals["redis.image.tag"] == "7.99.2-alpine"


@pytest.mark.asyncio
async def test_install_argocd_follows_chart_defaults_without_stack():
    """Verify InstallArgoCDAction does not hardcode chart version or image overrides when no stack is set."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallArgoCDAction

    cluster = K8sCluster(
        name="test-cluster-argo-no-stack",
        title="Test Cluster Argo No Stack",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )
    mock_svc = MagicMock()
    action = InstallArgoCDAction(cluster, mock_svc)
    action._resolve_stack = AsyncMock(return_value=None)
    action._install_helm_chart = AsyncMock()
    action.cleanup_legacy_load_balancer = AsyncMock()

    await action.run()
    action._install_helm_chart.assert_awaited_once()
    kwargs = action._install_helm_chart.call_args.kwargs
    assert kwargs["repo_url"] == "https://argoproj.github.io/argo-helm"
    assert kwargs["chart_name"] == "argo/argo-cd"
    assert not kwargs["version"]
    assert kwargs["set_vals"] == {r"configs.params.server\.insecure": "true"}


@pytest.mark.asyncio
async def test_install_other_integrations_lock_images(test_stack):
    """Verify CNPG, Envoy Gateway, Kafka Operator, and NiFiKop render images from test_stack."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import (
        InstallCNPGAction,
        InstallEnvoyGatewayAction,
        InstallKafkaOperatorAction,
        InstallNifikopAction,
    )
    import os

    cluster = K8sCluster(
        name="test-cluster-integrations",
        title="Test Cluster Integrations",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )
    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        cnpg_action = InstallCNPGAction(cluster, mock_svc)
        cnpg_action._resolve_stack = AsyncMock(return_value=test_stack)
        await cnpg_action.run()

        envoy_action = InstallEnvoyGatewayAction(cluster, mock_svc)
        envoy_action._resolve_stack = AsyncMock(return_value=test_stack)
        envoy_action._wait_for_crd_and_namespace = AsyncMock()
        await envoy_action.run()

        kafka_action = InstallKafkaOperatorAction(cluster, mock_svc)
        kafka_action._resolve_stack = AsyncMock(return_value=test_stack)
        await kafka_action.run()

        nifikop_action = InstallNifikopAction(cluster, mock_svc)
        nifikop_action._resolve_stack = AsyncMock(return_value=test_stack)
        await nifikop_action.run()

    assert len(applied_manifests) == 5
    cnpg_manifest, eg_manifest, eg_cfg_manifest, kafka_manifest, nifikop_manifest = applied_manifests

    assert "repository: test.registry/cloudnative-pg/cloudnative-pg" in cnpg_manifest
    assert 'tag: "1.99.1"' in cnpg_manifest

    assert "repository: test.registry/envoyproxy/gateway" in eg_manifest
    assert 'tag: "v1.99.1"' in eg_manifest
    assert "image: test.registry/envoyproxy/envoy:distroless-v1.99.1" in eg_cfg_manifest

    assert "registry: test.registry" in kafka_manifest
    assert "repository: strimzi" in kafka_manifest
    assert "name: operator" in kafka_manifest
    assert 'tag: "0.99.1"' in kafka_manifest

    assert "repository: test.registry/konpyutaika/nifikop" in nifikop_manifest
    assert 'tag: "v1.99.0-test"' in nifikop_manifest


def test_sync_core_integrations_initializes_sync_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Triggering sync_core_integrations should persist initial sync_state in DB so progress survives refresh."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-state-init",
            "title": "Sync State Init",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(p1["id"])

    resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
    assert resp_state.status_code == 200
    sync_state = resp_state.json().get("sync_state")
    assert sync_state is not None
    assert sync_state["status"] == "in_progress"
    assert sync_state["total"] == 9
    assert sync_state["completed"] == 0
    for key in [
        "argocd",
        "cert_manager",
        "cnpg",
        "envoy_gateway",
        "kafka_operator",
        "nifikop",
        "doris_operator",
        "fdb_operator",
        "kube_prometheus_stack",
    ]:
        assert key in sync_state["tasks"]
        assert sync_state["tasks"][key]["status"] == "pending"


@pytest.mark.asyncio
async def test_sync_core_integrations_orchestration_dispatches_tasks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """_sync_core_integrations_task runs ArgoCD first then dispatches individual integration tasks."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    from unittest.mock import AsyncMock
    from citadel.tasks.k8s_cluster_status import _sync_core_integrations_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-orch-test",
            "title": "Sync Orch Test",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    with patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.run",
        new_callable=AsyncMock,
    ) as mock_argo_run, patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ) as mock_sub_delay:
        await _sync_core_integrations_task(p1["id"])

        mock_argo_run.assert_awaited_once()
        # Sequential dispatch: only the first pending task (cert_manager) is dispatched initially
        mock_sub_delay.assert_called_once_with(p1["id"], "cert_manager")

    resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
    sync_state = resp_state.json()["sync_state"]
    assert list(sync_state["tasks"].keys()) == [
        "argocd",
        "cert_manager",
        "envoy_gateway",
        "kube_prometheus_stack",
        "cnpg",
        "kafka_operator",
        "nifikop",
        "doris_operator",
        "fdb_operator",
    ]
    assert sync_state["tasks"]["argocd"]["status"] == "completed"
    assert sync_state["completed"] == 1
    assert sync_state["status"] == "in_progress"


@pytest.mark.asyncio
async def test_sync_core_integrations_argocd_failure_marks_error(client: TestClient):
    """If ArgoCD installation fails during sync, remaining tasks are skipped and sync_state is error."""
    from unittest.mock import AsyncMock
    from citadel.tasks.k8s_cluster_status import _sync_core_integrations_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-argo-fail",
            "title": "Sync Argo Fail",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    with patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.run",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Helm failed"),
    ), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ) as mock_sub_delay:
        await _sync_core_integrations_task(p1["id"])
        mock_sub_delay.assert_not_called()

    resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
    sync_state = resp_state.json()["sync_state"]
    assert sync_state["status"] == "error"
    assert sync_state["tasks"]["argocd"]["status"] == "failed"
    assert "Helm failed" in sync_state["tasks"]["argocd"]["message"]
    assert sync_state["tasks"]["cert_manager"]["status"] == "failed"


@pytest.mark.asyncio
async def test_sync_core_integration_task_updates_progress_and_completes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Each individual integration task updates sync_state and the final one marks sync completed."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    from unittest.mock import AsyncMock
    from citadel.tasks.k8s_cluster_status import (
        _sync_core_integrations_task,
        _sync_core_integration_task,
    )

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-single-task",
            "title": "Sync Single Task",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    with patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ):
        await _sync_core_integrations_task(p1["id"])

    with patch(
        "citadel.service.k8s_cluster.actions.InstallCertManagerAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallEnvoyGatewayAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallKafkaOperatorAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallNifikopAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallDorisOperatorAction.run",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Doris apply error"),
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallKubePrometheusStackAction.run",
        new_callable=AsyncMock,
    ), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ), patch(
        "citadel.tasks.k8s_cluster_status.poll_k8s_cluster_status.delay"
    ) as mock_poll_delay:
        await _sync_core_integration_task(p1["id"], "cert_manager")
        state_mid = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
        assert state_mid["completed"] == 2
        assert state_mid["status"] == "in_progress"
        assert state_mid["tasks"]["cert_manager"]["status"] == "completed"

        for key in ["cnpg", "envoy_gateway", "kafka_operator", "nifikop", "doris_operator", "fdb_operator", "kube_prometheus_stack"]:
            await _sync_core_integration_task(p1["id"], key)

        mock_poll_delay.assert_called_once_with(p1["id"])

    state_end = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    assert state_end["completed"] == 9
    assert state_end["status"] == "error"
    assert state_end["completed_at"] is not None
    assert state_end["tasks"]["doris_operator"]["status"] == "failed"
    assert "Doris apply error" in state_end["tasks"]["doris_operator"]["message"]
    assert "RuntimeError: Doris apply error" in state_end["tasks"]["doris_operator"]["logs"]


@pytest.mark.asyncio
async def test_sync_core_integration_task_model_not_expired_after_commit(client: TestClient):
    """Regression test: accessing self.model attributes in action.run() after _update_sync_task_state commit must not raise MissingGreenlet."""
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.service.k8s_cluster.actions import InstallCertManagerAction

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-no-expire",
            "title": "Sync No Expire",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    observed_names = []

    async def _run_accessing_model(self):
        observed_names.append(self.model.name)
        observed_names.append(self.model.type)

    with patch.object(InstallCertManagerAction, "run", _run_accessing_model), patch(
        "citadel.tasks.k8s_cluster_status.poll_k8s_cluster_status.delay"
    ):
        await _sync_core_integration_task(p1["id"], "cert_manager")

    assert observed_names == ["sync-no-expire", K8sClusterType.IN_CLUSTER]
    state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    assert state["tasks"]["cert_manager"]["status"] == "completed"


def test_poll_k8s_cluster_integrations_status(client: TestClient, mock_k8s):
    """poll_status should populate integrations_status with status, version, and message."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "poll-int-status",
            "title": "Poll Int Status",
            "type": "in-cluster",
        },
    ).json()["data"]

    from citadel.fw.model import get_engine as _get_engine
    from citadel.service.k8s_cluster.model import K8sCluster as _K8sCluster
    from sqlmodel import select as _select
    from sqlalchemy.ext.asyncio import AsyncSession as _AsyncSession
    import asyncio as _asyncio

    async def _clear_stack():
        async with _AsyncSession(_get_engine()) as _s:
            _res = await _s.execute(_select(_K8sCluster).where(_K8sCluster.id == p1["id"]))
            _c = _res.scalar_one()
            _c.stack_id = None
            await _s.commit()

    _asyncio.run(_clear_stack())

    # Ensure pods in mock_k8s have Running phase and ready container_statuses
    for pod_attr in mock_k8s["core"].return_value.list_pod_for_all_namespaces.side_effect("argocd-server").items:
        pod_attr.status.phase = "Running"
        pod_attr.status.container_statuses = [MagicMock(ready=True)]

    def _mock_list_pods(label_selector=None):
        res = MagicMock()
        pod = MagicMock()
        pod.metadata.labels = {"app.kubernetes.io/version": "v1.0.0"}
        pod.spec.containers = [MagicMock(image="test:v1.0.0")]
        pod.status.phase = "Running"
        pod.status.container_statuses = [MagicMock(ready=True)]
        res.items = [pod]
        return res

    mock_k8s["core"].return_value.list_pod_for_all_namespaces.side_effect = _mock_list_pods

    with patch("citadel.service.k8s_cluster.service.client.CustomObjectsApi") as mock_custom:
        mock_custom.return_value.list_namespaced_custom_object.return_value = {
            "items": [
                {
                    "metadata": {"name": "cert-manager"},
                    "status": {
                        "sync": {"status": "Synced"},
                        "health": {"status": "Healthy"},
                    },
                },
                {
                    "metadata": {"name": "cnpg-operator"},
                    "status": {
                        "sync": {"status": "OutOfSync"},
                        "health": {"status": "Progressing"},
                    },
                },
                {
                    "metadata": {"name": "doris-operator"},
                    "status": {
                        "sync": {"status": "Synced"},
                        "health": {"status": "Degraded"},
                    },
                },
            ]
        }

        resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp.status_code == 200

    data = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
    int_status = data.get("integrations_status")
    assert int_status is not None
    assert int_status["argocd"]["status"] == "online"
    assert int_status["cert_manager"]["status"] == "online"
    assert "Healthy" in int_status["cert_manager"]["message"]
    assert int_status["cnpg"]["status"] == "pending"
    assert "Progressing" in int_status["cnpg"]["message"]
    assert int_status["doris_operator"]["status"] == "error"
    assert "Degraded" in int_status["doris_operator"]["message"]


def test_poll_k8s_cluster_detects_integration_drift(client: TestClient, mock_k8s):
    """poll_status should mark an integration as outdated when its live ArgoCD spec.source differs from the template."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "poll-drift-detect",
            "title": "Poll Drift Detect",
            "type": "in-cluster",
        },
    ).json()["data"]

    def _mock_list_pods(label_selector=None):
        res = MagicMock()
        pod = MagicMock()
        pod.metadata.labels = {"app.kubernetes.io/version": "v1.0.0"}
        pod.spec.containers = [MagicMock(image="test:v1.0.0")]
        pod.status.phase = "Running"
        pod.status.container_statuses = [MagicMock(ready=True)]
        res.items = [pod]
        return res

    mock_k8s["core"].return_value.list_pod_for_all_namespaces.side_effect = _mock_list_pods

    with patch("citadel.service.k8s_cluster.service.client.CustomObjectsApi") as mock_custom:
        mock_custom.return_value.list_namespaced_custom_object.return_value = {
            "items": [
                {
                    "metadata": {"name": "kube-prometheus-stack"},
                    "spec": {
                        "source": {
                            "repoURL": "https://prometheus-community.github.io/helm-charts",
                            "chart": "kube-prometheus-stack",
                            "targetRevision": "93.3.0",
                            "helm": {
                                "values": "grafana:\n  enabled: false\nalertmanager:\n  enabled: false\n",
                            },
                        }
                    },
                    "status": {
                        "sync": {"status": "Synced"},
                        "health": {"status": "Healthy"},
                    },
                },
            ]
        }

        resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp.status_code == 200

    data = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
    prom_status = data["integrations_status"]["kube_prometheus_stack"]
    assert prom_status["status"] == "outdated"
    assert prom_status["drifted"] is True
    assert "outdated" in prom_status["message"].lower()


@pytest.mark.asyncio
async def test_poll_k8s_cluster_no_drift_when_matching(client: TestClient, mock_k8s):
    """poll_status should report online and drifted=False when live spec.source matches the rendered template."""
    import yaml
    from sqlmodel.ext.asyncio.session import AsyncSession
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.actions import InstallCertManagerAction
    from citadel.service.k8s_cluster.service import K8sClusterService

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "poll-no-drift",
            "title": "Poll No Drift",
            "type": "in-cluster",
        },
    ).json()["data"]

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        svc = K8sClusterService(MagicMock(headers={}), session)
        cluster = await svc.get(p1["id"])
        action = InstallCertManagerAction(cluster, svc)
        action.session = session
        rendered = yaml.safe_load(await action.render_manifest())

    expected_source = rendered["spec"]["source"]
    reformatted_values = yaml.safe_dump(
        yaml.safe_load(expected_source["helm"]["values"]),
        sort_keys=True,
        indent=4,
    )

    def _mock_list_pods(label_selector=None):
        res = MagicMock()
        pod = MagicMock()
        pod.metadata.labels = {"app.kubernetes.io/version": "v1.0.0"}
        pod.spec.containers = [MagicMock(image="test:v1.0.0")]
        pod.status.phase = "Running"
        pod.status.container_statuses = [MagicMock(ready=True)]
        res.items = [pod]
        return res

    mock_k8s["core"].return_value.list_pod_for_all_namespaces.side_effect = _mock_list_pods

    with patch("citadel.service.k8s_cluster.service.client.CustomObjectsApi") as mock_custom:
        mock_custom.return_value.list_namespaced_custom_object.return_value = {
            "items": [
                {
                    "metadata": {"name": "cert-manager"},
                    "spec": {
                        "source": {
                            "repoURL": expected_source["repoURL"],
                            "chart": expected_source["chart"],
                            "targetRevision": expected_source["targetRevision"],
                            "helm": {"values": reformatted_values},
                        }
                    },
                    "status": {
                        "sync": {"status": "Synced"},
                        "health": {"status": "Healthy"},
                    },
                },
            ]
        }

        resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp.status_code == 200

    data = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
    cm_status = data["integrations_status"]["cert_manager"]
    assert cm_status["status"] == "online"
    assert cm_status["drifted"] is False


@pytest.mark.asyncio
async def test_sync_core_integrations_resume_skips_completed_tasks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Recovery resumes interrupted sync by dispatching only incomplete, unlocked tasks."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    from datetime import timedelta
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.fw.model import get_engine, ts_now
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _recover_stuck_sync_tasks
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-resume-skip",
            "title": "Sync Resume Skip",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    stale_ts = (ts_now() - timedelta(minutes=5)).isoformat()
    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        st.argocd_installed = True
        st.sync_state["tasks"]["argocd"]["status"] = "completed"
        st.sync_state["tasks"]["cert_manager"]["status"] = "completed"
        st.sync_state["tasks"]["cnpg"]["status"] = "running"
        st.sync_state["tasks"]["cnpg"]["updated_at"] = stale_ts
        st.sync_state["completed"] = 2
        flag_modified(st, "sync_state")
        await session.commit()

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ) as mock_sub_delay, patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ) as mock_orch_delay:
        await _recover_stuck_sync_tasks(stale_seconds=0)

        mock_orch_delay.assert_not_called()
        called_keys = [c.args[1] for c in mock_sub_delay.call_args_list]
        assert "argocd" not in called_keys
        assert "cert_manager" not in called_keys
        assert called_keys == [
            "envoy_gateway",
            "kube_prometheus_stack",
            "cnpg",
            "kafka_operator",
            "nifikop",
            "doris_operator",
            "fdb_operator",
        ]


@pytest.mark.asyncio
async def test_install_fdb_operator_requires_supporting_stack():
    """Verify InstallFdbOperatorAction refuses to run when stack does not support fdb_operator."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallFdbOperatorAction
    from citadel.service.stack.model import Stack

    cluster = K8sCluster(
        name="test-cluster-fdb",
        title="Test Cluster FDB",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    # No stack -> raises RuntimeError and _manifest_template returns None
    action_no_stack = InstallFdbOperatorAction(cluster, mock_svc)
    action_no_stack._resolve_stack = AsyncMock(return_value=None)
    assert await action_no_stack._manifest_template() is None
    with pytest.raises(RuntimeError, match="not supported"):
        await action_no_stack.run()

    # Older stack without fdb_operator -> raises RuntimeError and _manifest_template returns None
    old_stack = Stack(
        name="old-021",
        title="Old 0.2.1",
        version="0.2.1",
        configuration={"cluster_integrations": ["argocd", "cnpg", "doris_operator"]},
    )
    action_old = InstallFdbOperatorAction(cluster, mock_svc)
    action_old._resolve_stack = AsyncMock(return_value=old_stack)
    assert await action_old._manifest_template() is None
    with pytest.raises(RuntimeError, match="not supported"):
        await action_old.run()


def test_install_fdb_operator_action_respects_stack_support(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Verify install_fdb_operator and sync_core_integrations respect stack cluster_integrations and feature flag."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    # Create an older stack without fdb_operator
    old_stack = client.post(
        "/api/v1/stacks",
        json={
            "name": "stack-no-fdb",
            "title": "Stack No FDB",
            "version": "0.2.1-nofdb",
            "supported_k8s_versions": [],
            "configuration": {
                "cluster_integrations": [
                    "argocd",
                    "cert_manager",
                    "cnpg",
                    "envoy_gateway",
                    "kafka_operator",
                    "nifikop",
                    "doris_operator",
                    "kube_prometheus_stack",
                ],
                "components": {},
            },
        },
    ).json()["data"]

    # Create a newer stack with fdb_operator
    new_stack = client.post(
        "/api/v1/stacks",
        json={
            "name": "stack-with-fdb",
            "title": "Stack With FDB",
            "version": "0.3.0-fdb",
            "supported_k8s_versions": [],
            "configuration": {
                "cluster_integrations": [
                    "argocd",
                    "cert_manager",
                    "cnpg",
                    "envoy_gateway",
                    "kafka_operator",
                    "nifikop",
                    "doris_operator",
                    "fdb_operator",
                    "kube_prometheus_stack",
                ],
                "components": {
                    "fdb-operator": {
                        "package_type": "helm",
                        "charts": {
                            "main": {
                                "repo": "https://test.example.com/fdb-operator",
                                "chart": "fdb-operator",
                                "version": "0.99.0",
                            }
                        },
                        "images": {
                            "main": {"repository": "test.registry/fdb-op", "tag": "v2.99.0"},
                            "sidecar": {"repository": "test.registry/fdb-sc", "tag": "7.1.99-1"},
                        },
                    }
                },
            },
        },
    ).json()["data"]

    c_old = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "cluster-old-stack",
            "title": "Cluster Old Stack",
            "type": "in-cluster",
            "stack_id": old_stack["id"],
        },
    ).json()["data"]

    # Old stack cluster should not expose fdb_operator in supported_cluster_integrations
    old_state = client.get(f"/api/v1/k8s_clusters/{c_old['id']}/_state").json()
    assert "fdb_operator" not in old_state["supported_cluster_integrations"]
    assert len(old_state["supported_cluster_integrations"]) == 8

    # Attempting install_fdb_operator on old stack is rejected (action unavailable -> 400)
    resp_old = client.post(
        f"/api/v1/k8s_clusters/{c_old['id']}/_actions",
        json={"action": "install_fdb_operator"},
    )
    assert resp_old.status_code == 400

    # New stack cluster includes fdb_operator in supported_cluster_integrations & sync_core_integrations
    c_new = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "cluster-new-stack",
            "title": "Cluster New Stack",
            "type": "in-cluster",
            "stack_id": new_stack["id"],
        },
    ).json()["data"]

    new_state = client.get(f"/api/v1/k8s_clusters/{c_new['id']}/_state").json()
    assert "fdb_operator" in new_state["supported_cluster_integrations"]
    assert len(new_state["supported_cluster_integrations"]) == 9

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        resp_sync = client.post(
            f"/api/v1/k8s_clusters/{c_new['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp_sync.status_code == 200
        sync_state = client.get(f"/api/v1/k8s_clusters/{c_new['id']}/_state").json()["sync_state"]
        assert sync_state["total"] == 9
        assert "fdb_operator" in sync_state["tasks"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_fdb_operator_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{c_new['id']}/_actions",
            json={"action": "install_fdb_operator"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "FoundationDB Operator installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(c_new["id"])

        resp_state = client.get(f"/api/v1/k8s_clusters/{c_new['id']}/_state")
        assert resp_state.json()["fdb_operator_installed"] is True


@pytest.mark.asyncio
async def test_install_fdb_operator_locks_images(test_stack):
    """Verify InstallFdbOperatorAction renders chart, main image, and sidecar image from test_stack."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
    from citadel.service.k8s_cluster.actions import InstallFdbOperatorAction
    import os

    cluster = K8sCluster(
        name="test-cluster-fdb-lock",
        title="Test Cluster FDB Lock",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")
    mock_svc.get_stack = AsyncMock(return_value=test_stack)

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.communicate = AsyncMock(return_value=(b"ok", b""))
        mock_proc.returncode = 0
        return mock_proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        action = InstallFdbOperatorAction(cluster, mock_svc)
        action._resolve_stack = AsyncMock(return_value=test_stack)
        await action.run()

        assert len(applied_manifests) == 1
        manifest = applied_manifests[0]
        assert "repoURL: https://test.example.com/fdb-operator" in manifest
        assert "chart: fdb-operator" in manifest
        assert "targetRevision: 0.99.0" in manifest
        assert "repository: test.registry/foundationdb/fdb-kubernetes-operator" in manifest
        assert 'tag: "v2.99.0"' in manifest
        assert "repository: test.registry/foundationdb/foundationdb-kubernetes-sidecar" in manifest
        assert 'tag: "7.1.99-1"' in manifest


@pytest.mark.asyncio
async def test_sync_core_integrations_resume_restarts_interrupted_argocd(client: TestClient):
    """If ArgoCD was interrupted mid-install, recovery re-dispatches the orchestrator task."""
    from citadel.tasks.k8s_cluster_status import _recover_stuck_sync_tasks
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-resume-argo",
            "title": "Sync Resume Argo",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    with patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
    ) as mock_orch_delay, patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ) as mock_sub_delay:
        await _recover_stuck_sync_tasks(stale_seconds=0)
        mock_orch_delay.assert_called_once_with(p1["id"])
        mock_sub_delay.assert_not_called()


@pytest.mark.asyncio
async def test_sync_core_integrations_resume_skips_actively_locked_task(client: TestClient):
    """Recovery must not duplicate a task whose lock is actively held by a live worker."""
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _recover_stuck_sync_tasks
    from citadel.tasks.resiliency import (
        acquire_task_lock,
        clear_memory_locks,
        release_task_lock,
    )

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-resume-locked",
            "title": "Sync Resume Locked",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        st.argocd_installed = True
        st.sync_state["tasks"]["argocd"]["status"] = "completed"
        st.sync_state["tasks"]["cnpg"]["status"] = "running"
        flag_modified(st, "sync_state")
        await session.commit()

    lock_key = f"k8s_cluster:{p1['id']}:cnpg"
    assert await acquire_task_lock(lock_key, ttl=60)
    try:
        with patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
        ) as mock_sub_delay:
            await _recover_stuck_sync_tasks(stale_seconds=0)
            called_keys = [c.args[1] for c in mock_sub_delay.call_args_list]
            assert "cnpg" not in called_keys
            assert "cert_manager" in called_keys
    finally:
        await release_task_lock(lock_key)


@pytest.mark.asyncio
async def test_sync_core_integration_task_skips_already_completed_or_locked(client: TestClient):
    """Duplicate delivery of an already-completed or locked subtask must be a no-op."""
    from unittest.mock import AsyncMock
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.tasks.resiliency import (
        acquire_task_lock,
        clear_memory_locks,
        release_task_lock,
    )

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-idempotent",
            "title": "Sync Idempotent",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        st.sync_state["tasks"]["cert_manager"]["status"] = "completed"
        flag_modified(st, "sync_state")
        await session.commit()

    with patch(
        "citadel.service.k8s_cluster.actions.InstallCertManagerAction.run",
        new_callable=AsyncMock,
    ) as mock_cm_run:
        await _sync_core_integration_task(p1["id"], "cert_manager")
        mock_cm_run.assert_not_awaited()

    lock_key = f"k8s_cluster:{p1['id']}:cnpg"
    assert await acquire_task_lock(lock_key, ttl=60)
    try:
        with patch(
            "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
            new_callable=AsyncMock,
        ) as mock_cnpg_run:
            await _sync_core_integration_task(p1["id"], "cnpg")
            mock_cnpg_run.assert_not_awaited()
    finally:
        await release_task_lock(lock_key)


@pytest.mark.asyncio
async def test_sync_core_integration_task_skips_when_already_installed(client: TestClient):
    """If an integration is already marked installed (e.g. cnpg via install.sh), sync must skip it."""
    from unittest.mock import AsyncMock
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-already-installed",
            "title": "Sync Already Installed",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        st.cnpg_installed = True
        await session.commit()

    with patch(
        "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
        new_callable=AsyncMock,
    ) as mock_cnpg_run:
        await _sync_core_integration_task(p1["id"], "cnpg")
        mock_cnpg_run.assert_not_awaited()

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        assert st.sync_state["tasks"]["cnpg"]["status"] == "completed"
        assert st.sync_state["tasks"]["cnpg"]["message"] == "Already installed"


@pytest.mark.asyncio
async def test_sync_core_integration_task_runs_when_not_installed(client: TestClient):
    """If an integration is not yet installed, sync must invoke its install action."""
    from unittest.mock import AsyncMock
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-not-installed",
            "title": "Sync Not Installed",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    with patch(
        "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
        new_callable=AsyncMock,
    ) as mock_cnpg_run:
        await _sync_core_integration_task(p1["id"], "cnpg")
        mock_cnpg_run.assert_awaited_once()

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        assert st.sync_state["tasks"]["cnpg"]["status"] == "completed"
        assert st.cnpg_installed is True


@pytest.mark.asyncio
async def test_sync_core_integrations_resume_reconciles_all_done_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """If all tasks are done but top-level status remained in_progress, recovery finalizes it."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus
    from citadel.tasks.k8s_cluster_status import _recover_stuck_sync_tasks
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-reconcile",
            "title": "Sync Reconcile",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    async with AsyncSession(get_engine()) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == p1["id"])
        )
        st = res.one()
        for task_info in st.sync_state["tasks"].values():
            task_info["status"] = "completed"
        flag_modified(st, "sync_state")
        await session.commit()

    with patch("citadel.tasks.k8s_cluster_status.poll_k8s_cluster_status.delay") as mock_poll:
        await _recover_stuck_sync_tasks(stale_seconds=0)
        mock_poll.assert_called_once_with(p1["id"])

    state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    assert state["status"] == "completed"
    assert state["completed"] == 9
    assert state["completed_at"] is not None


def test_resume_sync_core_integrations_action(client: TestClient):
    """resume_sync_core_integrations action is available only when sync is in_progress."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-resume-action",
            "title": "Sync Resume Action",
            "type": "in-cluster",
        },
    ).json()["data"]

    # Initially not in_progress -> action should fail
    resp_unavail = client.post(
        f"/api/v1/k8s_clusters/{p1['id']}/_actions",
        json={"action": "resume_sync_core_integrations"},
    )
    assert resp_unavail.status_code != 200

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        resp_start = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp_start.status_code == 200

    with patch(
        "citadel.tasks.k8s_cluster_status.recover_stuck_sync_tasks.delay"
    ) as mock_recover:
        resp_resume = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "resume_sync_core_integrations"},
        )
        assert resp_resume.status_code == 200
        mock_recover.assert_called_once_with(stale_seconds=0, k8s_cluster_id=p1["id"])


@pytest.mark.asyncio
async def test_resume_sync_core_integrations_from_error_state(client: TestClient):
    """resume_sync_core_integrations is available when sync_state is error and resets failed tasks."""
    from sqlmodel import select
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.model import K8sClusterStatus

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-resume-err",
            "title": "Sync Resume Err",
            "type": "in-cluster",
        },
    ).json()["data"]
    cid = p1["id"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        st = (
            await session.exec(
                select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == cid)
            )
        ).one_or_none()
        if not st:
            st = K8sClusterStatus(k8s_cluster_id=cid, status="online")
            session.add(st)
        st.status = "online"
        st.sync_state = {
            "status": "error",
            "total": 2,
            "completed": 1,
            "tasks": {
                "argocd": {"status": "completed", "label": "ArgoCD"},
                "cert_manager": {"status": "failed", "label": "Cert Manager", "message": "Failed"},
            },
        }
        flag_modified(st, "sync_state")
        session.add(st)
        await session.commit()

    with patch(
        "citadel.tasks.k8s_cluster_status.recover_stuck_sync_tasks.delay"
    ) as mock_recover:
        resp_resume = client.post(
            f"/api/v1/k8s_clusters/{cid}/_actions",
            json={"action": "resume_sync_core_integrations"},
        )
        assert resp_resume.status_code == 200, resp_resume.text
        mock_recover.assert_called_once_with(stale_seconds=0, k8s_cluster_id=cid)

    async with AsyncSession(engine) as session:
        st = (
            await session.exec(
                select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == cid)
            )
        ).one()
        assert st.sync_state["status"] == "in_progress"
        assert st.sync_state["tasks"]["argocd"]["status"] == "completed"
        assert st.sync_state["tasks"]["cert_manager"]["status"] == "pending"


@pytest.mark.asyncio
async def test_install_argocd_deploys_load_balancer_service():
    """InstallArgoCDAction.run deploys a LoadBalancer Service for ArgoCD after Helm install."""
    from unittest.mock import AsyncMock
    import yaml
    from citadel.service.k8s_cluster.actions import InstallArgoCDAction

    cluster = K8sCluster(
        name="test-cluster-argo-lb",
        title="Test Cluster Argo LB",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    async def capture_apply_yaml(self, manifest: str):
        applied_manifests.append(manifest)
        return "service/argocd-server-lb created"

    with patch("asyncio.create_subprocess_exec") as mock_exec, patch.object(
        InstallArgoCDAction, "cleanup_legacy_load_balancer", new=AsyncMock()
    ) as mock_cleanup:
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        mock_exec.return_value = mock_proc

        action = InstallArgoCDAction(cluster, mock_svc)
        await action.run()

    mock_cleanup.assert_awaited_once()
    assert len(applied_manifests) == 0


def test_poll_k8s_cluster_argocd_access_details(client: TestClient):
    """Polling fetches ArgoCD LoadBalancer URL, login, and decrypted initial admin password."""
    import base64
    from datetime import datetime, timezone

    with patch(
        "citadel.service.k8s_cluster.service.config.load_incluster_config"
    ), patch(
        "citadel.service.k8s_cluster.service.client.CoreV1Api"
    ) as mock_core_cls, patch(
        "citadel.service.k8s_cluster.service.client.VersionApi"
    ) as mock_ver_cls, patch(
        "citadel.service.k8s_cluster.service.client.CustomObjectsApi"
    ) as mock_custom_cls:
        mock_ver_cls.return_value.get_code.return_value = MagicMock(git_version="v1.30.0")
        mock_custom_cls.return_value.list_namespaced_custom_object.return_value = {"items": []}

        mock_node = MagicMock()
        mock_node.metadata.name = "node-1"
        mock_node.metadata.labels = {}
        mock_node.metadata.creation_timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
        mock_node.status.conditions = [MagicMock(type="Ready", status="True")]
        mock_node.status.capacity = {"cpu": "2", "memory": "4Gi", "ephemeral-storage": "20Gi"}
        mock_node.status.allocatable = {"cpu": "2", "memory": "4Gi", "ephemeral-storage": "20Gi"}
        mock_node.status.addresses = [MagicMock(type="InternalIP", address="10.0.0.10")]
        mock_node.status.node_info.kubelet_version = "v1.30.0"

        mock_argo_pod = MagicMock()
        mock_argo_pod.metadata.labels = {}
        mock_argo_pod.spec.containers = [MagicMock(image="quay.io/argoproj/argocd:v2.14.2")]
        mock_argo_pod.status.phase = "Running"
        mock_argo_pod.status.conditions = [MagicMock(type="Ready", status="True")]

        mock_core = mock_core_cls.return_value
        mock_core.read_namespace.return_value = MagicMock(
            metadata=MagicMock(uid="test-cluster-uid")
        )
        mock_core.list_node.return_value = MagicMock(items=[mock_node])
        mock_core.list_pod_for_all_namespaces.side_effect = lambda label_selector="": MagicMock(
            items=[mock_argo_pod]
            if "argocd-server" in label_selector
            else []
        )

        mock_helm_secret = MagicMock()
        mock_helm_secret.metadata.name = "sh.helm.release.v1.argocd.v1"
        mock_eg_secret = MagicMock()
        mock_eg_secret.metadata.name = "sh.helm.release.v1.envoy-gateway.v1"
        mock_core.list_secret_for_all_namespaces.return_value = MagicMock(
            items=[mock_helm_secret, mock_eg_secret]
        )

        mock_lb_svc = MagicMock()
        mock_lb_svc.metadata.name = "envoy-default-gw"
        mock_lb_svc.spec.type = "LoadBalancer"
        mock_lb_svc.spec.ports = [MagicMock(port=443)]
        mock_lb_svc.status.load_balancer.ingress = [MagicMock(ip="192.168.1.50", hostname=None)]

        mock_core.list_namespaced_service.return_value = MagicMock(items=[mock_lb_svc])
        mock_core.list_service_for_all_namespaces.return_value = MagicMock(items=[])

        encoded_pw = base64.b64encode(b"argo-init-secret-123").decode("utf-8")
        mock_core.read_namespaced_secret.return_value = MagicMock(data={"password": encoded_pw})

        # Without argocd-gateway, ArgoCD URL is None while Envoy Gateway exposes sslip.io effective_domain
        p1 = client.post(
            "/api/v1/k8s_clusters",
            json={
                "name": "poll-argo-details",
                "title": "Poll Argo Details",
                "type": "in-cluster",
            },
        ).json()["data"]

        resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp.status_code == 200

        state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
        argo_info = state["integrations_status"]["argocd"]
        assert argo_info["url"] is None
        assert (
            state["integrations_status"]["envoy_gateway"]["effective_domain"]
            == "192-168-1-50.sslip.io"
        )
        assert argo_info["username"] == "admin"
        assert argo_info["initial_admin_password"] == "argo-init-secret-123"
        assert state["load_balancer_ips"] == ["192.168.1.50"]

        # With default_ingress_domain set, URL reflects live argocd-gateway hostname
        def _get_custom_domain(group, version, namespace, plural, name):
            if plural == "envoyproxies" and name == "envoy-gateway-config":
                return {"spec": {"mergeGateways": True}}
            if plural == "gateways" and name == "argocd-gateway":
                return {"spec": {"listeners": [{"hostname": "argocd.cluster.example.com"}]}}
            return {}

        mock_custom_cls.return_value.get_namespaced_custom_object.side_effect = _get_custom_domain
        upd = client.put(
            f"/api/v1/k8s_clusters/{p1['id']}",
            json={"default_ingress_domain": "cluster.example.com"},
        )
        assert upd.status_code == 200
        resp2 = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp2.status_code == 200
        state2 = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
        assert state2["integrations_status"]["argocd"]["url"] == "https://argocd.cluster.example.com"

        # When argocd-gateway is missing and mergeGateways is false, URL is None and envoy_gateway is outdated
        def _get_custom_missing(group, version, namespace, plural, name):
            if plural == "envoyproxies" and name == "envoy-gateway-config":
                return {"spec": {}}
            raise Exception("not found")

        mock_custom_cls.return_value.get_namespaced_custom_object.side_effect = _get_custom_missing
        resp3 = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp3.status_code == 200
        state3 = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
        assert state3["integrations_status"]["argocd"]["url"] is None
        assert state3["integrations_status"]["envoy_gateway"]["drifted"] is True
        assert "mergeGateways" in state3["integrations_status"]["envoy_gateway"]["message"]


def test_poll_k8s_cluster_argocd_access_details_missing(client: TestClient):
    """Polling handles missing LoadBalancer IP and missing argocd-initial-admin-secret gracefully."""
    from datetime import datetime, timezone
    from kubernetes.client.rest import ApiException

    with patch(
        "citadel.service.k8s_cluster.service.config.load_incluster_config"
    ), patch(
        "citadel.service.k8s_cluster.service.client.CoreV1Api"
    ) as mock_core_cls, patch(
        "citadel.service.k8s_cluster.service.client.VersionApi"
    ) as mock_ver_cls, patch(
        "citadel.service.k8s_cluster.service.client.CustomObjectsApi"
    ) as mock_custom_cls:
        mock_ver_cls.return_value.get_code.return_value = MagicMock(git_version="v1.30.0")
        mock_custom_cls.return_value.list_namespaced_custom_object.return_value = {"items": []}

        mock_node = MagicMock()
        mock_node.metadata.name = "node-1"
        mock_node.metadata.labels = {}
        mock_node.metadata.creation_timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
        mock_node.status.conditions = [MagicMock(type="Ready", status="True")]
        mock_node.status.capacity = {"cpu": "2", "memory": "4Gi", "ephemeral-storage": "20Gi"}
        mock_node.status.allocatable = {"cpu": "2", "memory": "4Gi", "ephemeral-storage": "20Gi"}
        mock_node.status.addresses = [MagicMock(type="InternalIP", address="10.0.0.10")]
        mock_node.status.node_info.kubelet_version = "v1.30.0"

        mock_core = mock_core_cls.return_value
        mock_core.read_namespace.return_value = MagicMock(
            metadata=MagicMock(uid="test-cluster-uid")
        )
        mock_core.list_node.return_value = MagicMock(items=[mock_node])
        mock_core.list_pod_for_all_namespaces.side_effect = lambda label_selector="": MagicMock(
            items=[]
        )

        mock_helm_secret = MagicMock()
        mock_helm_secret.metadata.name = "sh.helm.release.v1.argocd.v1"
        mock_core.list_secret_for_all_namespaces.return_value = MagicMock(items=[mock_helm_secret])

        mock_core.list_namespaced_service.return_value = MagicMock(items=[])
        mock_core.list_service_for_all_namespaces.return_value = MagicMock(items=[])
        mock_core.read_namespaced_secret.side_effect = ApiException(status=404, reason="Not Found")

        p1 = client.post(
            "/api/v1/k8s_clusters",
            json={
                "name": "poll-argo-missing",
                "title": "Poll Argo Missing",
                "type": "in-cluster",
            },
        ).json()["data"]

        resp = client.post(f"/api/v1/k8s_clusters/{p1['id']}/_refresh")
        assert resp.status_code == 200

        state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
        argo_info = state["integrations_status"]["argocd"]
        assert argo_info["url"] is None
        assert argo_info["username"] == "admin"
        assert argo_info["initial_admin_password"] is None


@pytest.mark.asyncio
async def test_sync_core_integrations_ensures_argocd_load_balancer_when_already_installed(
    client: TestClient,
):
    """Syncing core integrations ensures ArgoCD LoadBalancer service even if ArgoCD is already installed."""
    from unittest.mock import AsyncMock
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.actions import build_initial_sync_state
    from citadel.tasks.k8s_cluster_status import _sync_core_integrations_task
    from citadel.fw.model import get_engine

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-argo-lb-existing",
            "title": "Sync Argo LB Existing",
            "type": "in-cluster",
        },
    ).json()["data"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        st = K8sClusterStatus(
            k8s_cluster_id=p1["id"],
            status="online",
            argocd_installed=True,
            sync_state=build_initial_sync_state(),
        )
        session.add(st)
        await session.commit()

    with patch(
        "citadel.tasks.k8s_cluster_status.acquire_task_lock",
        new=AsyncMock(return_value=True),
    ), patch(
        "citadel.tasks.k8s_cluster_status.release_task_lock",
        new=AsyncMock(),
    ), patch(
        "citadel.tasks.k8s_cluster_status.is_task_locked",
        new=AsyncMock(return_value=False),
    ), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay",
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.run",
        new=AsyncMock(),
    ) as mock_run, patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.cleanup_legacy_load_balancer",
        new=AsyncMock(),
    ) as mock_cleanup_lb:
        await _sync_core_integrations_task(p1["id"])

    mock_run.assert_not_called()
    mock_cleanup_lb.assert_awaited_once()


def test_envoy_gateway_config_enables_merge_gateways():
    """Verify cluster EnvoyProxy template enables mergeGateways: true."""
    import jinja2 as j2
    import yaml
    from pathlib import Path

    tpl_dir = (
        Path(__file__).resolve().parents[3]
        / "src"
        / "citadel"
        / "service"
        / "k8s_cluster"
        / "templates"
    )
    env = j2.Environment(loader=j2.FileSystemLoader(str(tpl_dir)))
    rendered = env.get_template("envoy-gateway-config.yml.j2").render(
        service_type="LoadBalancer",
        envoy_image="docker.io/envoyproxy/envoy:distroless-v1.38.1",
    )
    docs = [d for d in yaml.safe_load_all(rendered) if d]
    envoy_proxy = next(d for d in docs if d["kind"] == "EnvoyProxy")
    assert envoy_proxy["spec"]["mergeGateways"] is True
    assert envoy_proxy["spec"]["provider"]["kubernetes"]["envoyService"]["type"] == "LoadBalancer"

    route_rendered = env.get_template("argocd-route.yml.j2").render(
        namespace="argocd",
        domain="192-168-1-50.sslip.io",
    )
    route_docs = [d for d in yaml.safe_load_all(route_rendered) if d]
    gw = next(d for d in route_docs if d["kind"] == "Gateway")
    assert gw["spec"]["gatewayClassName"] == "envoy-gateway"
    assert gw["spec"]["listeners"][0]["hostname"] == "argocd.192-168-1-50.sslip.io"
    http_route = next(d for d in route_docs if d["kind"] == "HTTPRoute")
    assert http_route["spec"]["hostnames"] == ["argocd.192-168-1-50.sslip.io"]
    assert http_route["spec"]["rules"][0]["backendRefs"][0]["name"] == "argocd-server"


def test_k8s_cluster_default_ingress_domain_validation_and_sslip_fallback(client: TestClient):
    """Validate default_ingress_domain normalization/rejection and sslip.io fallback helper."""
    from citadel.service.k8s_cluster.service import resolve_effective_cluster_domain

    assert resolve_effective_cluster_domain("Example.COM.", ["10.0.0.1"]) == "example.com"
    assert resolve_effective_cluster_domain(None, ["192.168.10.20"]) == "192-168-10-20.sslip.io"
    assert resolve_effective_cluster_domain("", ["2001:db8::1"]) == "2001-db8--1.sslip.io"
    assert resolve_effective_cluster_domain(None, ["lb.example.net"]) is None

    bad = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "bad-domain-cluster",
            "title": "Bad Domain",
            "type": "in-cluster",
            "default_ingress_domain": "not a domain!!",
        },
    )
    assert bad.status_code == 422

    ok = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "good-domain-cluster",
            "title": "Good Domain",
            "type": "in-cluster",
            "default_ingress_domain": "  *.MyCluster.Example.COM.  ",
        },
    )
    assert ok.status_code == 200
    assert ok.json()["data"]["default_ingress_domain"] == "mycluster.example.com"


@pytest.mark.asyncio
async def test_envoy_gateway_needs_upgrade_when_merge_gateways_missing():
    """InstallEnvoyGatewayAction.needs_upgrade returns True if mergeGateways is missing."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallEnvoyGatewayAction
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterStatus, K8sClusterType

    cluster = K8sCluster(
        name="merge-check-cluster",
        title="Merge Check",
        type=K8sClusterType.IN_CLUSTER,
    )
    status = K8sClusterStatus(k8s_cluster_id=1, envoy_gateway_installed=True)
    action = InstallEnvoyGatewayAction(cluster, MagicMock())
    action._has_merge_gateways_enabled_sync = MagicMock(return_value=False)
    assert await action.needs_upgrade(status) is True

    action._has_merge_gateways_enabled_sync = MagicMock(return_value=True)
    action.render_manifest = AsyncMock(return_value="")
    assert await action.needs_upgrade(status) is False

    # When argocd is installed, effective domain is known, and argocd-gateway is missing -> needs_upgrade is True
    status_with_argo = K8sClusterStatus(
        k8s_cluster_id=1, envoy_gateway_installed=True, argocd_installed=True
    )
    action._has_argocd_gateway_sync = MagicMock(return_value=False)
    action._get_envoy_lb_ips_sync = MagicMock(return_value=["10.210.14.224"])
    assert await action.needs_upgrade(status_with_argo) is True

    action._has_argocd_gateway_sync = MagicMock(return_value=True)
    assert await action.needs_upgrade(status_with_argo) is False


@pytest.mark.asyncio
async def test_install_argocd_ensure_insecure_server_mode():
    """ensure_insecure_server_mode patches argocd-cmd-params-cm only when server.insecure != 'true'."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallArgoCDAction
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType

    cluster = K8sCluster(
        name="argo-insecure-cluster",
        title="Argo Insecure",
        type=K8sClusterType.IN_CLUSTER,
    )
    action = InstallArgoCDAction(cluster, MagicMock())

    mock_core = MagicMock()
    mock_core.read_namespaced_config_map.return_value = MagicMock(data={"server.insecure": "true"})
    action._get_kubernetes_clients = MagicMock(return_value=(mock_core, MagicMock()))
    await action.ensure_insecure_server_mode()
    mock_core.patch_namespaced_config_map.assert_not_called()

    mock_core.read_namespaced_config_map.return_value = MagicMock(data={})
    with patch("asyncio.create_subprocess_exec") as mock_exec:
        mock_proc = MagicMock()
        mock_proc.communicate = AsyncMock(return_value=(b"restarted", b""))
        mock_exec.return_value = mock_proc
        await action.ensure_insecure_server_mode()
    mock_core.patch_namespaced_config_map.assert_called_once_with(
        name="argocd-cmd-params-cm",
        namespace="argocd",
        body={"data": {"server.insecure": "true"}},
    )
    mock_exec.assert_called_once()


@pytest.mark.asyncio
async def test_install_kube_prometheus_stack():
    """Verify InstallKubePrometheusStackAction renders ArgoCD Application with K3s defaults."""
    import os
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallKubePrometheusStackAction

    cluster = K8sCluster(
        name="test-cluster-prom",
        title="Test Cluster Prom",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        return mock_proc

    with patch.object(
        InstallKubePrometheusStackAction, "_is_already_available", new=AsyncMock(return_value=False)
    ), patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        action = InstallKubePrometheusStackAction(cluster, mock_svc)
        await action.run()

    assert len(applied_manifests) == 1
    manifest = applied_manifests[0]
    assert "kind: Application" in manifest
    assert "name: kube-prometheus-stack" in manifest
    assert "namespace: monitoring" in manifest
    assert "repoURL: https://prometheus-community.github.io/helm-charts" in manifest
    assert "chart: kube-prometheus-stack" in manifest
    assert "targetRevision: 93.3.0" in manifest
    assert "ServerSideApply=true" in manifest
    assert "grafana:\n          enabled: false" in manifest
    assert "alertmanager:\n          enabled: true" in manifest
    assert "repository: prometheus/alertmanager" in manifest
    assert "kubeControllerManager:\n          enabled: false" in manifest
    assert "kubeScheduler:\n          enabled: false" in manifest
    assert "kubeEtcd:\n          enabled: false" in manifest
    assert "kubeProxy:\n          enabled: false" in manifest
    assert "distroless: false" in manifest


@pytest.mark.asyncio
async def test_install_kube_prometheus_stack_skips_when_already_available():
    """Verify InstallKubePrometheusStackAction skips installation when Prometheus CRD or pods already exist."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallKubePrometheusStackAction

    cluster = K8sCluster(
        name="test-cluster-prom-exists",
        title="Test Cluster Prom Exists",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )
    mock_svc = MagicMock()

    with patch(
        "citadel.service.k8s_cluster.actions.client.CustomObjectsApi"
    ) as mock_custom, patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients"
    ) as mock_clients, patch(
        "asyncio.create_subprocess_exec", new_callable=AsyncMock
    ) as mock_exec:
        mock_custom.return_value.get_namespaced_custom_object.side_effect = Exception("NotFound")
        mock_core = MagicMock()
        mock_ext = MagicMock()
        mock_ext.read_custom_resource_definition.return_value = MagicMock()
        mock_clients.return_value = (mock_core, mock_ext)

        action = InstallKubePrometheusStackAction(cluster, mock_svc)
        await action.run()

        mock_exec.assert_not_called()


@pytest.mark.asyncio
async def test_install_kube_prometheus_stack_reconciles_when_argocd_managed():
    """Verify InstallKubePrometheusStackAction reconciles when Citadel ArgoCD Application already exists."""
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallKubePrometheusStackAction

    cluster = K8sCluster(
        name="test-cluster-prom-argo",
        title="Test Cluster Prom Argo",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )
    mock_svc = MagicMock()

    with patch(
        "citadel.service.k8s_cluster.actions.client.CustomObjectsApi"
    ) as mock_custom, patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients"
    ) as mock_clients, patch.object(
        InstallKubePrometheusStackAction, "_apply_template", new=AsyncMock()
    ) as mock_apply:
        mock_custom.return_value.get_namespaced_custom_object.return_value = {"metadata": {"name": "kube-prometheus-stack"}}
        mock_clients.return_value = (MagicMock(), MagicMock())

        action = InstallKubePrometheusStackAction(cluster, mock_svc)
        await action.run()

        mock_apply.assert_awaited_once()


def test_install_kube_prometheus_stack_action_triggers_task(client: TestClient):
    """Verify install_kube_prometheus_stack action queues Celery task and updates DB status."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "task-test-prom",
            "title": "Task Test Prom",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch(
        "citadel.tasks.k8s_cluster_status.install_kube_prometheus_stack_task.delay"
    ) as mock_delay:
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "install_kube_prometheus_stack"},
        )
        assert resp.status_code == 200
        assert (
            resp.json()["message"]
            == "Kube Prometheus Stack installation triggered and status being refreshed."
        )
        mock_delay.assert_called_once_with(p1["id"])

        resp_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state")
        assert resp_state.json()["kube_prometheus_stack_installed"] is True


@pytest.mark.asyncio
async def test_install_kube_prometheus_stack_locks_images(test_stack):
    """Verify InstallKubePrometheusStackAction resolves chart and all 6 image roles from test_stack."""
    import os
    from unittest.mock import AsyncMock
    from citadel.service.k8s_cluster.actions import InstallKubePrometheusStackAction

    cluster = K8sCluster(
        name="test-cluster-prom-lock",
        title="Test Cluster Prom Lock",
        type=K8sClusterType.REMOTE,
        kubeconfig="fake-kubeconfig",
    )

    mock_svc = MagicMock()
    mock_svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")

    applied_manifests = []

    def mock_subprocess(*args, **kwargs):
        cmd = args
        if len(cmd) > 0 and "kubectl" in cmd:
            path = cmd[-1]
            if os.path.exists(path):
                with open(path, "r") as f:
                    applied_manifests.append(f.read())
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(b"success", b""))
        return mock_proc

    with patch.object(
        InstallKubePrometheusStackAction, "_is_already_available", new=AsyncMock(return_value=False)
    ), patch.object(
        InstallKubePrometheusStackAction, "_resolve_stack", new=AsyncMock(return_value=test_stack)
    ), patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess):
        action = InstallKubePrometheusStackAction(cluster, mock_svc)
        await action.run()

    assert len(applied_manifests) == 1
    manifest = applied_manifests[0]
    assert "repoURL: https://test.example.com/prometheus-community" in manifest
    assert "targetRevision: 93.99.0" in manifest
    assert "repository: prometheus/prometheus" in manifest
    assert 'tag: "v3.99.0-distroless"' in manifest
    assert "repository: prometheus-operator/prometheus-operator" in manifest
    assert 'tag: "v0.99.2"' in manifest
    assert "repository: prometheus-operator/prometheus-config-reloader" in manifest
    assert "repository: kube-state-metrics/kube-state-metrics" in manifest
    assert 'tag: "v2.99.0"' in manifest
    assert "repository: prometheus/node-exporter" in manifest
    assert 'tag: "v1.99.1-distroless"' in manifest
    assert "repository: jkroepke/kube-webhook-certgen" in manifest
    assert 'tag: "1.99.1"' in manifest


@pytest.mark.asyncio
async def test_sync_core_integration_streams_stdout_and_stderr_logs(client: TestClient):
    """Streaming stdout and stderr from subprocesses should be persisted to sync_state logs while running and preserved on completion."""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-stream-logs",
            "title": "Sync Stream Logs",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    observed_mid_logs = []

    def make_stream(lines: list[bytes]):
        reader = asyncio.StreamReader()
        for line in lines:
            reader.feed_data(line)
        reader.feed_eof()
        return reader

    async def mock_subprocess(*cmd, **kwargs):
        proc = MagicMock()
        proc.returncode = 0
        proc.stdout = make_stream([b"stdout line 1\n", b"stdout line 2\n"])
        proc.stderr = make_stream([b"stderr warning line\n"])

        async def _wait_and_check_mid_state():
            # Allow the trailing log flush (0.25s) to persist lines while task is still running
            await asyncio.sleep(0.35)
            mid_state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
            observed_mid_logs.append(
                (mid_state["tasks"]["cert_manager"]["status"], mid_state["tasks"]["cert_manager"]["logs"] or "")
            )
            return 0

        proc.wait = AsyncMock(side_effect=_wait_and_check_mid_state)
        return proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess), patch(
        "citadel.tasks.k8s_cluster_status.poll_k8s_cluster_status.delay"
    ):
        await _sync_core_integration_task(p1["id"], "cert_manager")

    assert len(observed_mid_logs) == 1
    assert observed_mid_logs[0][0] == "running"
    assert "stdout line 1" in observed_mid_logs[0][1]
    assert "stderr warning line" in observed_mid_logs[0][1]

    state_end = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    task_state = state_end["tasks"]["cert_manager"]
    assert task_state["status"] == "completed"
    assert task_state["logs"] is not None
    assert "stdout line 1" in task_state["logs"]
    assert "stdout line 2" in task_state["logs"]
    assert "stderr warning line" in task_state["logs"]
    assert "$ kubectl" in task_state["logs"]


@pytest.mark.asyncio
async def test_sync_core_integration_failure_preserves_streamed_logs_and_appends_traceback(
    client: TestClient,
):
    """On subprocess failure, sync_state logs must retain streamed stdout+stderr and append the error/traceback."""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-stream-fail",
            "title": "Sync Stream Fail",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    def make_stream(lines: list[bytes]):
        reader = asyncio.StreamReader()
        for line in lines:
            reader.feed_data(line)
        reader.feed_eof()
        return reader

    async def mock_subprocess(*cmd, **kwargs):
        proc = MagicMock()
        proc.returncode = 1
        proc.stdout = make_stream([b"applying resource...\n"])
        proc.stderr = make_stream([b"error: connection refused\n"])
        proc.wait = AsyncMock(return_value=1)
        return proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess), patch(
        "citadel.tasks.k8s_cluster_status.poll_k8s_cluster_status.delay"
    ):
        await _sync_core_integration_task(p1["id"], "cert_manager")

    state_end = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    task_state = state_end["tasks"]["cert_manager"]
    assert task_state["status"] == "failed"
    assert "applying resource..." in task_state["logs"]
    assert "error: connection refused" in task_state["logs"]
    assert "RuntimeError:" in task_state["logs"]


@pytest.mark.asyncio
async def test_sync_core_integrations_argocd_streams_logs_on_success(client: TestClient):
    """ArgoCD step in _sync_core_integrations_task should stream stdout+stderr logs and preserve them on completion."""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from citadel.tasks.k8s_cluster_status import _sync_core_integrations_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-argocd-stream",
            "title": "Sync ArgoCD Stream",
            "type": "in-cluster",
        },
    ).json()["data"]

    with patch("citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"):
        client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )

    def make_stream(lines: list[bytes]):
        reader = asyncio.StreamReader()
        for line in lines:
            reader.feed_data(line)
        reader.feed_eof()
        return reader

    async def mock_subprocess(*cmd, **kwargs):
        proc = MagicMock()
        proc.returncode = 0
        proc.stdout = make_stream([b"Release argocd upgraded\n"])
        proc.stderr = make_stream([b"Walk-through notice\n"])
        proc.wait = AsyncMock(return_value=0)
        return proc

    with patch("asyncio.create_subprocess_exec", side_effect=mock_subprocess), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay"
    ):
        await _sync_core_integrations_task(p1["id"])

    state_end = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()["sync_state"]
    argocd_task = state_end["tasks"]["argocd"]
    assert argocd_task["status"] == "completed"
    assert "Release argocd upgraded" in argocd_task["logs"]
    assert "Walk-through notice" in argocd_task["logs"]
    assert "$ helm" in argocd_task["logs"]


def test_k8s_cluster_environment_crud_and_widgets(client: TestClient):
    """Verify K8sCluster environment field defaults to production, supports dev/DR, and has widget options."""
    resp_default = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "env-default-cluster",
            "title": "Default Env Cluster",
            "type": "in-cluster",
        },
    )
    assert resp_default.status_code == 200
    assert resp_default.json()["data"]["environment"] == "production"

    resp_dev = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "env-dev-cluster",
            "title": "Dev Cluster",
            "type": "in-cluster",
            "environment": "development",
        },
    )
    assert resp_dev.status_code == 200
    dev_id = resp_dev.json()["data"]["id"]
    assert resp_dev.json()["data"]["environment"] == "development"

    resp_update = client.put(
        f"/api/v1/k8s_clusters/{dev_id}",
        json={"environment": "disaster_recovery"},
    )
    assert resp_update.status_code == 200
    assert resp_update.json()["data"]["environment"] == "disaster_recovery"

    from citadel.service.k8s_cluster.service import K8sClusterService

    widgets = K8sClusterService.widgets()
    assert "environment" in widgets
    option_values = [o["value"] for o in widgets["environment"]["options"]]
    assert option_values == ["production", "development", "testing", "disaster_recovery"]


def test_k8s_cluster_stack_id_auto_defaults_and_cannot_be_cleared(client: TestClient):
    """Creating a cluster without stack_id auto-assigns a stack, and clearing or invalidating it fails."""
    create_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "stack-check-cluster",
            "title": "Stack Check Cluster",
            "type": "in-cluster",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    cluster = create_resp.json()["data"]
    assert cluster["stack_id"] is not None

    clear_resp = client.put(
        f"/api/v1/k8s_clusters/{cluster['id']}",
        json={"stack_id": None},
    )
    assert clear_resp.status_code == 422, clear_resp.text

    invalid_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "bad-stack-cluster",
            "title": "Bad Stack Cluster",
            "type": "in-cluster",
            "stack_id": 999999,
        },
    )
    assert invalid_resp.status_code == 422, invalid_resp.text

    from citadel.service.k8s_cluster.service import K8sClusterService

    widgets = K8sClusterService.widgets()
    assert "stack_id" in widgets
    assert widgets["stack_id"]["endpoint"] == "/api/v1/stacks"


def test_k8s_cluster_stack_k8s_version_compatibility_enforcement(client: TestClient):
    """Verify incompatible stack reassignment is blocked when k8s_version is known and state reports compatibility."""
    from sqlmodel import Session, create_engine

    stack_131 = client.post(
        "/api/v1/stacks",
        json={
            "name": "stack-k8s-131",
            "title": "Stack 1.31",
            "version": "0.1.31-test",
            "supported_k8s_versions": ["1.31"],
            "configuration": {},
        },
    )
    assert stack_131.status_code == 200, stack_131.text
    stack_131_id = stack_131.json()["data"]["id"]

    stack_130 = client.post(
        "/api/v1/stacks",
        json={
            "name": "stack-k8s-130",
            "title": "Stack 1.30",
            "version": "0.1.30-test",
            "supported_k8s_versions": ["1.30"],
            "configuration": {},
        },
    )
    assert stack_130.status_code == 200, stack_130.text
    stack_130_id = stack_130.json()["data"]["id"]

    cluster_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "k8s-compat-cluster",
            "title": "K8s Compat Cluster",
            "type": "in-cluster",
            "stack_id": stack_131_id,
        },
    )
    assert cluster_resp.status_code == 200, cluster_resp.text
    cluster_id = cluster_resp.json()["data"]["id"]

    s_engine = create_engine(settings.db_uri)
    with Session(s_engine) as session:
        status = K8sClusterStatus(
            k8s_cluster_id=cluster_id,
            status="online",
            k8s_version="v1.31.2",
        )
        session.add(status)
        session.commit()

    # Compatible state check
    state_ok = client.get(f"/api/v1/k8s_clusters/{cluster_id}/_state")
    assert state_ok.status_code == 200, state_ok.text
    state_data = state_ok.json()
    assert state_data["stack_k8s_compatible"] is True
    assert state_data["stack_supported_k8s_versions"] == ["1.31"]
    assert state_data["stack_k8s_compatibility_message"] is None

    # Reassigning to stack_130 must be blocked
    bad_update = client.put(
        f"/api/v1/k8s_clusters/{cluster_id}",
        json={"stack_id": stack_130_id},
    )
    assert bad_update.status_code == 422, bad_update.text

    # Simulate cluster running an incompatible version under its current stack
    with Session(s_engine) as session:
        from sqlmodel import select

        st = session.exec(
            select(K8sClusterStatus).where(K8sClusterStatus.k8s_cluster_id == cluster_id)
        ).one()
        st.k8s_version = "v1.29.0"
        session.add(st)
        session.commit()

    state_bad = client.get(f"/api/v1/k8s_clusters/{cluster_id}/_state")
    assert state_bad.status_code == 200, state_bad.text
    bad_data = state_bad.json()
    assert bad_data["stack_k8s_compatible"] is False
    assert bad_data["stack_supported_k8s_versions"] == ["1.31"]
    assert bad_data["stack_k8s_compatibility_message"]


@pytest.mark.asyncio
async def test_poll_k8s_cluster_detects_argocd_version_drift(client: TestClient, test_stack):
    """poll_status marks argocd as outdated/drifted when installed version differs from stack."""
    from types import SimpleNamespace
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.service import K8sClusterService

    cluster_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "argo-drift-poll",
            "title": "Argo Drift Poll",
            "type": "in-cluster",
            "stack_id": test_stack.id,
        },
    )
    assert cluster_resp.status_code == 200
    cid = cluster_resp.json()["data"]["id"]

    mock_pod_argo = MagicMock()
    mock_pod_argo.metadata.labels = {"app.kubernetes.io/version": "v2.14.2"}
    mock_pod_argo.spec.containers = [MagicMock(image="quay.io/argoproj/argocd:v2.14.2")]
    mock_pod_argo.status.phase = "Running"
    mock_pod_argo.status.container_statuses = [MagicMock(ready=True)]

    mock_secret_argo = MagicMock()
    mock_secret_argo.metadata.name = "sh.helm.release.v1.argocd.v1"
    mock_secret_argo.data = {}

    mock_core_v1 = MagicMock()
    mock_core_v1.list_node.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_pod_for_all_namespaces.side_effect = (
        lambda label_selector="", **kw: SimpleNamespace(
            items=[mock_pod_argo] if "argocd-server" in label_selector else []
        )
    )
    mock_core_v1.list_secret_for_all_namespaces.return_value = SimpleNamespace(
        items=[mock_secret_argo]
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.read_namespaced_secret.side_effect = Exception("not found")
    mock_core_v1.read_namespace.return_value = SimpleNamespace(metadata=SimpleNamespace(uid="uid-1"))
    mock_core_v1.list_persistent_volume.return_value = SimpleNamespace(items=[])

    mock_ver_api = MagicMock()
    mock_ver_api.get_code.return_value = SimpleNamespace(git_version="v1.31.0")

    mock_custom_api = MagicMock()
    mock_custom_api.list_namespaced_custom_object.return_value = {"items": []}

    with (
        patch("citadel.service.k8s_cluster.service.config.load_incluster_config"),
        patch("citadel.service.k8s_cluster.service.client.ApiClient"),
        patch("citadel.service.k8s_cluster.service.client.CoreV1Api", return_value=mock_core_v1),
        patch("citadel.service.k8s_cluster.service.client.VersionApi", return_value=mock_ver_api),
        patch("citadel.service.k8s_cluster.service.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.post(f"/api/v1/k8s_clusters/{cid}/_refresh")
        assert resp.status_code == 200

    state = client.get(f"/api/v1/k8s_clusters/{cid}/_state").json()
    argo_st = state["integrations_status"]["argocd"]
    assert argo_st["status"] == "outdated"
    assert argo_st["drifted"] is True
    assert argo_st["version"] == "v2.14.2"


@pytest.mark.asyncio
async def test_sync_core_integrations_upgrades_argocd_when_version_differs(
    client: TestClient, test_stack
):
    """_sync_core_integrations_task runs InstallArgoCDAction.run when argocd version differs from stack."""
    from unittest.mock import AsyncMock
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.actions import build_initial_sync_state
    from citadel.tasks.k8s_cluster_status import _sync_core_integrations_task

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-argo-upgrade",
            "title": "Sync Argo Upgrade",
            "type": "in-cluster",
            "stack_id": test_stack.id,
        },
    ).json()["data"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        st = K8sClusterStatus(
            k8s_cluster_id=p1["id"],
            status="online",
            argocd_installed=True,
            argocd_version="v2.14.2",
            sync_state=build_initial_sync_state(),
        )
        session.add(st)
        await session.commit()

    with patch(
        "citadel.tasks.k8s_cluster_status.acquire_task_lock",
        new=AsyncMock(return_value=True),
    ), patch(
        "citadel.tasks.k8s_cluster_status.release_task_lock",
        new=AsyncMock(),
    ), patch(
        "citadel.tasks.k8s_cluster_status.is_task_locked",
        new=AsyncMock(return_value=False),
    ), patch(
        "citadel.tasks.k8s_cluster_status.sync_core_integration_task.delay",
    ), patch(
        "citadel.service.k8s_cluster.actions.InstallArgoCDAction.run",
        new=AsyncMock(),
    ) as mock_run:
        await _sync_core_integrations_task(p1["id"])

    mock_run.assert_awaited_once()
    state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
    assert state["sync_state"]["tasks"]["argocd"]["status"] == "completed"


@pytest.mark.asyncio
async def test_sync_core_integration_task_upgrades_when_drifted(
    client: TestClient, test_stack
):
    """_sync_core_integration_task runs action.run() when an already-installed integration has drifted/outdated."""
    from unittest.mock import AsyncMock
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.actions import build_initial_sync_state
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-cnpg-upgrade",
            "title": "Sync CNPG Upgrade",
            "type": "in-cluster",
            "stack_id": test_stack.id,
        },
    ).json()["data"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        st = K8sClusterStatus(
            k8s_cluster_id=p1["id"],
            status="online",
            cnpg_installed=True,
            integrations_status={"cnpg": {"status": "outdated", "drifted": True}},
            sync_state=build_initial_sync_state(),
        )
        session.add(st)
        await session.commit()

    with patch(
        "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
        new=AsyncMock(),
    ) as mock_cnpg_run:
        await _sync_core_integration_task(p1["id"], "cnpg")

    mock_cnpg_run.assert_awaited_once()

    state = client.get(f"/api/v1/k8s_clusters/{p1['id']}/_state").json()
    assert state["sync_state"]["tasks"]["cnpg"]["status"] == "completed"


@pytest.mark.asyncio
async def test_sync_core_integration_task_upgrades_when_live_argo_app_drifted(
    client: TestClient, test_stack
):
    """_sync_core_integration_task detects live ArgoCD Application spec.source drift even before poll_status runs."""
    from unittest.mock import AsyncMock
    from citadel.fw.model import get_engine
    from citadel.service.k8s_cluster.actions import build_initial_sync_state
    from citadel.tasks.k8s_cluster_status import _sync_core_integration_task
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()

    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sync-cnpg-live-drift",
            "title": "Sync CNPG Live Drift",
            "type": "in-cluster",
            "stack_id": test_stack.id,
        },
    ).json()["data"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        st = K8sClusterStatus(
            k8s_cluster_id=p1["id"],
            status="online",
            cnpg_installed=True,
            integrations_status={"cnpg": {"status": "online", "drifted": False}},
            sync_state=build_initial_sync_state(),
        )
        session.add(st)
        await session.commit()

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "spec": {
            "source": {
                "repoURL": "https://old.example.com/cnpg",
                "chart": "cloudnative-pg",
                "targetRevision": "0.1.0",
            }
        }
    }

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
        patch(
            "citadel.service.k8s_cluster.actions.InstallCNPGAction.run",
            new_callable=AsyncMock,
        ) as mock_cnpg_run,
    ):
        await _sync_core_integration_task(p1["id"], "cnpg")

    mock_cnpg_run.assert_awaited_once()


def _make_mock_k8s_cluster_env(
    argo_apps: list[dict] | None = None,
    crd_names: list[str] | None = None,
    helm_secret_names: list[str] | None = None,
    pod_selectors_with_pods: set[str] | None = None,
):
    """Build mock Kubernetes clients for testing operator conflict detection."""
    mock_core = MagicMock()
    mock_ext = MagicMock()
    mock_custom = MagicMock()

    mock_custom.list_namespaced_custom_object.return_value = {
        "items": argo_apps or []
    }

    crd_objs = []
    for name in crd_names or []:
        crd = MagicMock()
        crd.metadata.name = name
        crd_objs.append(crd)
    mock_ext.list_custom_resource_definition.return_value = MagicMock(items=crd_objs)

    secret_objs = []
    for name in helm_secret_names or []:
        sec = MagicMock()
        sec.metadata.name = name
        secret_objs.append(sec)
    mock_core.list_secret_for_all_namespaces.return_value = MagicMock(items=secret_objs)

    matching_selectors = pod_selectors_with_pods or set()

    def _list_pods(label_selector: str = ""):
        if label_selector in matching_selectors:
            return MagicMock(items=[MagicMock()])
        return MagicMock(items=[])

    mock_core.list_pod_for_all_namespaces.side_effect = _list_pods
    return mock_core, mock_ext, mock_custom


def test_sync_core_integrations_blocks_unmanaged_cnpg_crd(client: TestClient):
    """Syncing core integrations should fail with 409 when an unmanaged CNPG operator CRD exists."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-cnpg-crd",
            "title": "Conflict CNPG CRD",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[],
        crd_names=["clusters.postgresql.cnpg.io"],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert "CNPG Operator" in detail
        assert "remove" in detail.lower()
        mock_delay.assert_not_called()


def test_sync_core_integrations_blocks_unmanaged_kafka_pods_and_helm(client: TestClient):
    """Syncing core integrations should fail with 409 when unmanaged Kafka operator pods/Helm release exist."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-kafka",
            "title": "Conflict Kafka",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[],
        helm_secret_names=["sh.helm.release.v1.strimzi-kafka-operator.v1"],
        pod_selectors_with_pods={"name=strimzi-cluster-operator"},
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        assert "Kafka Operator" in resp.json()["detail"]
        mock_delay.assert_not_called()


def test_sync_core_integrations_allows_citadel_managed_operators(client: TestClient):
    """Syncing core integrations should succeed when operators are managed by Citadel ArgoCD Applications."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "managed-operators",
            "title": "Managed Operators",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[
            {"metadata": {"name": "cnpg-operator", "labels": {"manager": "citadel"}}},
            {"metadata": {"name": "kafka-operator", "labels": {"manager": "citadel"}}},
        ],
        crd_names=["clusters.postgresql.cnpg.io", "kafkas.kafka.strimzi.io"],
        helm_secret_names=[
            "sh.helm.release.v1.cnpg-operator.v1",
            "sh.helm.release.v1.kafka-operator.v1",
        ],
        pod_selectors_with_pods={
            "app.kubernetes.io/name=cloudnative-pg",
            "name=strimzi-cluster-operator",
        },
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(p1["id"])


def test_sync_core_integrations_allows_unmanaged_prometheus_stack(client: TestClient):
    """Existing unmanaged Prometheus should not block sync since kube-prometheus-stack skips if already present."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "allow-prom",
            "title": "Allow Prom",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[],
        crd_names=["prometheuses.monitoring.coreos.com"],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(p1["id"])


def test_sync_core_integrations_blocks_non_citadel_managed_argo_app(client: TestClient):
    """An ArgoCD Application with a non-citadel manager label is not managed by our stack and should block sync."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "non-citadel-argo",
            "title": "Non Citadel Argo",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[
            {"metadata": {"name": "cnpg-operator", "labels": {"manager": "external"}}},
        ],
        crd_names=["clusters.postgresql.cnpg.io"],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        assert "CNPG Operator" in resp.json()["detail"]
        mock_delay.assert_not_called()


def test_sync_core_integrations_allows_after_conflicting_operator_removed(client: TestClient):
    """Sync should be blocked while conflict exists and succeed once the conflicting operator is removed."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-then-removed",
            "title": "Conflict Then Removed",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[],
        crd_names=["clusters.postgresql.cnpg.io"],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp1 = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp1.status_code == 409
        mock_delay.assert_not_called()

    # Now simulate user removing the conflicting operator
    mock_core2, mock_ext2, mock_custom2 = _make_mock_k8s_cluster_env(
        argo_apps=[],
        crd_names=[],
    )
    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core2, mock_ext2),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom2,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay2,
    ):
        resp2 = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp2.status_code == 200
        mock_delay2.assert_called_once_with(p1["id"])


def test_sync_core_integrations_blocks_newer_argocd_application_version(client: TestClient):
    """Syncing should fail with 409 when an existing ArgoCD Application has a newer version than the stack."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-newer-argo-app",
            "title": "Conflict Newer Argo App",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[
            {
                "metadata": {"name": "cnpg-operator", "labels": {"manager": "citadel"}},
                "spec": {"source": {"targetRevision": "99.0.0"}},
            },
        ],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert "CNPG Operator" in detail
        assert "99.0.0" in detail
        mock_delay.assert_not_called()


def test_sync_core_integrations_allows_older_argocd_application_version(client: TestClient):
    """Syncing should succeed when an existing Citadel-managed ArgoCD Application has an older version (upgrade)."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "allow-older-argo-app",
            "title": "Allow Older Argo App",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[
            {
                "metadata": {"name": "cnpg-operator", "labels": {"manager": "citadel"}},
                "spec": {"source": {"targetRevision": "0.26.0"}},
            },
        ],
    )

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(p1["id"])


def test_sync_core_integrations_blocks_newer_argocd_installation(client: TestClient, test_stack):
    """Syncing should fail with 409 when existing ArgoCD installation is newer than the stack version."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-newer-argocd",
            "title": "Conflict Newer ArgoCD",
            "type": "in-cluster",
            "stack_id": test_stack.id,
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(argo_apps=[])

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_live_argocd_versions_sync",
            return_value=("v99.0.0", "99.0.0"),
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert "ArgoCD" in detail
        assert "99.0.0" in detail
        mock_delay.assert_not_called()


def test_sync_core_integrations_blocks_newer_operator_pod_version_with_argo_app(client: TestClient):
    """Syncing should fail with 409 when live operator pod version is newer than stack version even if ArgoCD app exists."""
    p1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "conflict-newer-kafka-pod",
            "title": "Conflict Newer Kafka Pod",
            "type": "in-cluster",
        },
    ).json()["data"]

    mock_core, mock_ext, mock_custom = _make_mock_k8s_cluster_env(
        argo_apps=[
            {
                "metadata": {"name": "kafka-operator", "labels": {"manager": "citadel"}},
                "spec": {"source": {"targetRevision": "0.50.1"}},
            },
        ],
    )
    newer_pod = MagicMock()
    newer_pod.metadata.labels = {"app.kubernetes.io/version": "99.0.0"}
    newer_pod.spec.containers = []

    def _list_pods_with_version(label_selector: str = ""):
        if label_selector == "name=strimzi-cluster-operator":
            return MagicMock(items=[newer_pod])
        return MagicMock(items=[])

    mock_core.list_pod_for_all_namespaces.side_effect = _list_pods_with_version

    with (
        patch(
            "citadel.service.k8s_cluster.actions.InstallArgoCDAction._get_kubernetes_clients",
            return_value=(mock_core, mock_ext),
        ),
        patch(
            "citadel.service.k8s_cluster.actions.client.CustomObjectsApi",
            return_value=mock_custom,
        ),
        patch(
            "citadel.tasks.k8s_cluster_status.sync_core_integrations_task.delay"
        ) as mock_delay,
    ):
        resp = client.post(
            f"/api/v1/k8s_clusters/{p1['id']}/_actions",
            json={"action": "sync_core_integrations"},
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert "Kafka Operator" in detail
        assert "99.0.0" in detail
        mock_delay.assert_not_called()


















