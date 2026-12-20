# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
import yaml
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import Request
from pydantic import ValidationError
from citadel.config import settings
from citadel.crypto import encrypt_password
from citadel.platform_service.doris import DorisPlatform, DorisPlatformService, DorisPlatformState
from citadel.platform_service.doris.poller import DorisPoller
from citadel.fw.model import AsyncSession

# Ensure encryption key is configured for tests
settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="


@pytest.fixture
def mock_service_dependencies():
    """Provides mock request and session objects for service tests."""
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    session.add = MagicMock()
    return request, session


def test_doris_resource_defaults():
    """Test default values for Doris platform model."""
    model = DorisPlatform(name="test-doris", title="Test Doris", project_id=1)
    assert model.fe_replicas == 3
    assert model.be_replicas == 3
    assert model.fe_storage_size == "10Gi"
    assert model.be_storage_size == "50Gi"
    assert model.fe_cpu_request == 1.0
    assert model.fe_cpu_limit == 2.0
    assert model.fe_mem_request == 3.0
    assert model.fe_mem_limit == 4.0
    assert model.fe_jvm_xms_gb == 3.0
    assert model.fe_jvm_xmx_gb == 3.0
    assert model.be_cpu_request == 2.0
    assert model.be_cpu_limit == 4.0
    assert model.be_mem_request == 4.0
    assert model.be_mem_limit == 8.0
    assert model.ms_cpu_request == 0.5
    assert model.ms_cpu_limit == 1.0
    assert model.ms_mem_request == 1.0
    assert model.ms_mem_limit == 2.0
    assert model.be_mem_limit_pct == 80
    assert model.be_max_compaction_threads == 4
    assert model.admin_password is not None
    assert len(model.admin_password) >= 16
    assert model.operator_password is not None
    assert len(model.operator_password) >= 16


def test_doris_cpu_validation():
    """Test that FE and BE CPU request cannot exceed limits."""
    # Invalid FE CPU
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "fe_cpu_request": 4.0,
                "fe_cpu_limit": 2.0,
            }
        )
    assert "FE CPU request cannot be greater than FE CPU limit" in str(excinfo.value)

    # Invalid BE CPU
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "be_cpu_request": 4.0,
                "be_cpu_limit": 2.0,
            }
        )
    assert "BE CPU request cannot be greater than BE CPU limit" in str(excinfo.value)


def test_doris_mem_validation():
    """Test that FE and BE Memory request cannot exceed limits."""
    # Invalid FE Memory
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "fe_mem_request": 8.0,
                "fe_mem_limit": 4.0,
            }
        )
    assert "FE Memory request cannot be greater than FE Memory limit" in str(excinfo.value)

    # Invalid BE Memory
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "be_mem_request": 8.0,
                "be_mem_limit": 4.0,
            }
        )
    assert "BE Memory request cannot be greater than BE Memory limit" in str(excinfo.value)

    # Invalid FE JVM Xmx >= fe_mem_limit
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "fe_mem_request": 8.0,
                "fe_mem_limit": 8.0,
                "fe_jvm_xmx_gb": 8.0,
            }
        )
    assert "FE JVM max heap" in str(excinfo.value)

    # Invalid BE mem_limit_pct out of range
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "be_mem_limit_pct": 95,
            }
        )
    assert "be_mem_limit_pct" in str(excinfo.value)


def test_doris_replica_count_validation():
    """Test that FE and BE replica counts are validated properly."""
    # FE replicas must be odd positive numbers
    for valid_fe in [1, 3, 5, 7]:
        model = DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "fe_replicas": valid_fe,
            }
        )
        assert model.fe_replicas == valid_fe

    for invalid_fe in [0, 2, 4, -1]:
        with pytest.raises(ValidationError) as excinfo:
            DorisPlatform.model_validate(
                {
                    "name": "test-doris",
                    "title": "Test Doris",
                    "project_id": 1,
                    "fe_replicas": invalid_fe,
                }
            )
        assert "FE replicas must be an odd positive number" in str(excinfo.value)

    # BE replicas must be positive
    for valid_be in [1, 2, 3, 5]:
        model = DorisPlatform.model_validate(
            {
                "name": "test-doris",
                "title": "Test Doris",
                "project_id": 1,
                "be_replicas": valid_be,
            }
        )
        assert model.be_replicas == valid_be

    for invalid_be in [0, -1]:
        with pytest.raises(ValidationError) as excinfo:
            DorisPlatform.model_validate(
                {
                    "name": "test-doris",
                    "title": "Test Doris",
                    "project_id": 1,
                    "be_replicas": invalid_be,
                }
            )
        assert "BE replicas must be at least 1" in str(excinfo.value)


@pytest.mark.asyncio
async def test_doris_template_vars(mock_service_dependencies):
    """Test that template_vars generates expected template values."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        name="doris-cluster",
        title="Doris Analytics",
        project_id=1,
        fe_replicas=3,
        be_replicas=3,
        fe_storage_size="10Gi",
        be_storage_size="50Gi",
    )

    svc._resolve_namespace = AsyncMock(return_value="test-ns")
    mock_project = MagicMock(
        name="default",
        title="Default Project",
        ingress_domain="apps.example.com",
        k8s_cluster_id=None,
    )
    svc.project = AsyncMock(return_value=mock_project)

    vars_dict = await svc.template_vars(model)

    assert vars_dict["name"] == "doris-cluster"
    assert vars_dict["fe_replicas"] == 3
    assert vars_dict["be_replicas"] == 3
    assert vars_dict["fe_storage_size"] == "10Gi"
    assert vars_dict["be_storage_size"] == "50Gi"
    assert vars_dict["fe_image"] == "apache/doris"
    assert vars_dict["fe_image_tag"] == "fe-4.1.5"
    assert vars_dict["be_image"] == "apache/doris"
    assert vars_dict["be_image_tag"] == "be-4.1.5"
    assert vars_dict["ingress_domain"] == "apps.example.com"
    assert vars_dict["namespace"] == "test-ns"
    assert vars_dict["operator_username"] == "doris_operator"
    assert vars_dict["operator_password"] is not None


@pytest.mark.asyncio
async def test_doris_render_manifests(mock_service_dependencies):
    """Test rendering Kubernetes manifests from templates."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        name="doris-main",
        title="Doris Main",
        project_id=1,
    )

    svc._resolve_namespace = AsyncMock(return_value="proj1")
    mock_project = MagicMock(
        name="proj1",
        title="Project One",
        ingress_domain="apps.example.com",
        k8s_cluster_id=None,
    )
    svc.project = AsyncMock(return_value=mock_project)

    manifests = await svc.render_manifests(model)
    docs = [d for d in yaml.safe_load_all(manifests) if d]
    assert "kind: Application" in manifests
    assert "kind: Secret" in manifests
    assert "kind: Service" in manifests
    assert "kind: HTTPRoute" in manifests
    assert "kind: Job" in manifests
    assert "doris-main" in manifests
    assert "doris-main-mysql-lb" in manifests
    assert "doris_operator" in manifests
    assert "type: ClusterIP" in manifests
    assert "type: LoadBalancer" in manifests
    assert "port: 3306" in manifests
    assert "targetPort: 9030" in manifests
    assert "type: NodePort" not in manifests
    assert not any(d.get("kind") == "ConfigMap" for d in docs)

    route = next(d for d in docs if d.get("kind") == "HTTPRoute")
    assert route["spec"]["rules"][0]["backendRefs"][0] == {
        "name": "doris-main-fe-service",
        "port": 8030,
    }

    lb_svc = next(
        d for d in docs if d.get("kind") == "Service" and d["metadata"]["name"] == "doris-main-mysql-lb"
    )
    assert lb_svc["spec"]["selector"] == {
        "app.doris.ownerreference/name": "doris-main-fe",
        "app.kubernetes.io/component": "fe",
    }
    assert "app.kubernetes.io/instance" not in lb_svc["spec"]["selector"]

    job = next(d for d in docs if d.get("kind") == "Job")
    job_script = job["spec"]["template"]["spec"]["containers"][0]["command"][2]
    assert 'FE_HOST="doris-main-fe-service.proj1.svc.cluster.local"' in job_script

    app = next(d for d in docs if d.get("kind") == "Application")
    vals = yaml.safe_load(app["spec"]["source"]["helm"]["values"])
    fe_conf = vals["feSpec"]["configMap"]["fe.conf"]
    assert "JAVA_OPTS_FOR_JDK_17" in fe_conf
    assert "-Xms3072m" in fe_conf
    assert "-Xmx3072m" in fe_conf
    be_conf = vals["beSpec"]["configMap"]["be.conf"]
    assert "mem_limit = 80%" in be_conf
    assert "max_compaction_threads = 4" in be_conf


@pytest.mark.asyncio
async def test_doris_poller(mock_service_dependencies):
    """Test DorisPoller updating state from cluster info."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=10,
        name="doris-test",
        title="Doris Test",
        project_id=1,
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisPlatformState(platform_id=10, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    with patch("asyncio.to_thread") as mock_thread:
        mock_thread.return_value = (
            "online",
            "Sync: Synced, Health: Healthy | Pods: FE 3/3, BE 3/3",
            {
                "sync": {"status": "Synced"},
                "health": {"status": "Healthy"},
                "load_balancer_ips": ["10.20.30.40"],
            },
            [],
            [{"hostname": "node1", "ipv4": "192.168.1.100", "ipv6": None}],
        )

        poller = DorisPoller(svc, model)
        await poller.poll()

        assert state.status == "online"
        assert state.node_ports == []
        assert state.extra_data["load_balancer_ips"] == ["10.20.30.40"]
        assert state.query_uri == "mysql://root:supersecret123@10.20.30.40:3306"
        assert state.admin_password == "supersecret123"
        assert state.operator_user == "doris_operator"
        assert state.fe_http_uri == "https://doris-test.example.com"

        # Fallback to internal service when LoadBalancer IP is not yet assigned
        mock_thread.return_value = (
            "online",
            "Sync: Synced, Health: Healthy | Pods: FE 3/3, BE 3/3",
            {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
            [],
            [{"hostname": "node1", "ipv4": "192.168.1.100", "ipv6": None}],
        )
        await poller.poll()
        assert state.query_uri == "mysql://root:supersecret123@doris-test-fe-service.default.svc.cluster.local:9030"


def _make_mock_pod(name: str, phase: str = "Running", ready: bool = True) -> MagicMock:
    """Create a mock Kubernetes pod object for Doris poller tests."""
    pod = MagicMock()
    pod.metadata.name = name
    pod.status.phase = phase
    container_status = MagicMock()
    container_status.ready = ready
    pod.status.container_statuses = [container_status]
    return pod


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "argo_health,fe_replicas,be_replicas,fe_ready_count,be_ready_count,expected_status",
    [
        # ArgoCD says Healthy, but 0/3 pods are up -> must be pending
        ("Healthy", 3, 3, 0, 0, "pending"),
        # ArgoCD says Healthy, FE is 3/3 but BE is 2/3 -> must be pending
        ("Healthy", 3, 3, 3, 2, "pending"),
        # ArgoCD says Healthy, FE is 2/3 and BE is 3/3 -> must be pending
        ("Healthy", 3, 3, 2, 3, "pending"),
        # ArgoCD says Healthy, FE is 3/3 and BE is 3/3 -> online
        ("Healthy", 3, 3, 3, 3, "online"),
        # Custom replica configuration (1 FE, 2 BE) all ready -> online
        ("Healthy", 1, 2, 1, 2, "online"),
        # ArgoCD says Degraded even when pods are ready -> error
        ("Degraded", 3, 3, 3, 3, "error"),
    ],
)
async def test_doris_poller_instance_counts(
    mock_service_dependencies,
    argo_health,
    fe_replicas,
    be_replicas,
    fe_ready_count,
    be_ready_count,
    expected_status,
):
    """Test DorisPoller compares running FE/BE pods against configured replicas."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=11,
        name="doris-test",
        title="Doris Test",
        project_id=1,
        fe_replicas=fe_replicas,
        be_replicas=be_replicas,
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisPlatformState(platform_id=11, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    fe_pods = [
        _make_mock_pod(f"doris-test-fe-{i}", phase="Running", ready=(i < fe_ready_count))
        for i in range(fe_replicas)
    ]
    be_pods = [
        _make_mock_pod(f"doris-test-be-{i}", phase="Running", ready=(i < be_ready_count))
        for i in range(be_replicas)
    ]

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "sync": {"status": "Synced"},
            "health": {"status": argo_health},
        }
    }

    mock_core_v1 = MagicMock()
    mock_pod_list = MagicMock()
    mock_pod_list.items = fe_pods + be_pods
    mock_core_v1.list_namespaced_pod.return_value = mock_pod_list
    mock_core_v1.read_namespaced_service.side_effect = Exception("not found")
    mock_node_list = MagicMock()
    mock_node_list.items = []
    mock_core_v1.list_node.return_value = mock_node_list

    with (
        patch("citadel.platform_service.doris.poller.config.load_incluster_config"),
        patch("citadel.platform_service.doris.poller.client.ApiClient"),
        patch(
            "citadel.platform_service.doris.poller.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
        patch(
            "citadel.platform_service.doris.poller.client.CoreV1Api",
            return_value=mock_core_v1,
        ),
    ):
        poller = DorisPoller(svc, model)
        await poller.poll()

    assert state.status == expected_status
    if expected_status != "error":
        assert f"FE {fe_ready_count}/{fe_replicas}" in state.message
        assert f"BE {be_ready_count}/{be_replicas}" in state.message


def test_doris_decoupled_validation():
    """Test validation rules for decoupled compute-storage mode."""
    # Valid decoupled model
    model = DorisPlatform.model_validate(
        {
            "name": "doris-decoupled",
            "title": "Doris Decoupled",
            "project_id": 1,
            "deployment_mode": "decoupled",
            "platform_fdb_id": 1,
            "s3_storage_id": 1,
            "s3_location": "s3://doris-warehouse/doris-data",
            "storage_vault_name": "main_s3_vault",
            "compute_group_name": "cg_analytics",
            "ms_replicas": 2,
        }
    )
    assert model.deployment_mode == "decoupled"
    assert model.platform_fdb_id == 1
    assert model.s3_location == "s3://doris-warehouse/doris-data"
    assert model.compute_group_name == "cg_analytics"

    # Missing platform_fdb_id in decoupled mode
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
            }
        )
    assert "platform_fdb_id is required" in str(excinfo.value)

    # Missing s3_storage_id in decoupled mode
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "platform_fdb_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
            }
        )
    assert "s3_storage_id is required" in str(excinfo.value)

    # Missing s3_location in decoupled mode
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "   ",
            }
        )
    assert "s3_location is required" in str(excinfo.value)

    # Invalid s3_location URI format
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "doris-warehouse/prefix",
            }
        )
    assert "s3_location must be a valid S3 URI" in str(excinfo.value)

    # Invalid MS CPU request > limit
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
                "ms_cpu_request": 4.0,
                "ms_cpu_limit": 2.0,
            }
        )
    assert "MetaService CPU request cannot be greater than limit" in str(excinfo.value)

    # Invalid compute_group_name
    with pytest.raises(ValidationError) as excinfo:
        DorisPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "deployment_mode": "decoupled",
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
                "compute_group_name": "123-invalid",
            }
        )
    assert "compute_group_name" in str(excinfo.value)


@pytest.mark.asyncio
async def test_doris_decoupled_template_vars_and_manifests(mock_service_dependencies):
    """Test template_vars and manifest rendering for decoupled Doris mode."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=20,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        storage_vault_name="s3_vault_1",
        compute_group_name="cg1",
        fe_replicas=1,
        be_replicas=2,
        ms_replicas=1,
        admin_password=encrypt_password("adminpass123"),
        operator_password=encrypt_password("oppass123"),
    )

    mock_project = MagicMock()
    mock_project.name = "analytics"
    mock_project.title = "Analytics"
    mock_project.ingress_domain = "apps.example.com"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_s3 = MagicMock()
    mock_s3.endpoint_url = "https://s3.example.com"
    mock_s3.region = "us-east-1"
    mock_s3.access_key = "AKIA_TEST"
    mock_s3.secret_key = encrypt_password("SECRET_TEST")
    mock_s3.verify_ssl = True

    mock_s3_svc = MagicMock()
    mock_s3_svc.get = AsyncMock(return_value=mock_s3)

    mock_fdb_svc = MagicMock()
    mock_fdb_svc.get = AsyncMock(return_value=MagicMock(name="fdb-shared"))
    mock_fdb_svc.get.return_value.name = "fdb-shared"
    mock_fdb_svc._resolve_namespace = AsyncMock(return_value="fdb-ns")

    with (
        patch(
            "citadel.platform_service.doris.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ) as mock_get_s3_svc,
        patch(
            "citadel.platform_service.doris.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        vars_dict = await svc.template_vars(model)
        mock_get_s3_svc.assert_awaited_once_with(request, session)
        assert vars_dict["deployment_mode"] == "decoupled"
        assert vars_dict["fdb_cluster_name"] == "fdb-shared"
        assert vars_dict["fdb_namespace"] == "fdb-ns"
        assert vars_dict["s3_endpoint"] == "https://s3.example.com"
        assert vars_dict["s3_region"] == "us-east-1"
        assert vars_dict["s3_access_key"] == "AKIA_TEST"
        assert vars_dict["s3_secret_key"] == "SECRET_TEST"
        assert vars_dict["s3_bucket"] == "my-doris-bucket"
        assert vars_dict["s3_prefix"] == "cluster-1"
        assert vars_dict["ms_image"] == "apache/doris"
        assert vars_dict["ms_image_tag"] == "ms-4.1.5"
        assert vars_dict["disaggregated_chart_name"] == "doris-disaggregated"
        assert vars_dict["fe_service_name"] == "doris-cloud-fe"

        manifests = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifests) if d]
        assert "chart: doris-disaggregated" in manifests
        assert "fdbClusterName: \"fdb-shared\"" in manifests
        assert "namespace: \"fdb-ns\"" in manifests
        assert "msSpec:" in manifests
        assert "computeGroupNames:" in manifests
        assert "- cg1" in manifests
        assert "computeSpec:" in manifests
        assert "CREATE STORAGE VAULT IF NOT EXISTS" in manifests
        assert "SET ${STORAGE_VAULT_NAME} AS DEFAULT STORAGE VAULT" in manifests

        route = next(d for d in docs if d.get("kind") == "HTTPRoute")
        assert route["spec"]["rules"][0]["backendRefs"][0] == {
            "name": "doris-cloud-fe",
            "port": 8030,
        }

        lb_svc = next(
            d for d in docs if d.get("kind") == "Service" and d["metadata"]["name"] == "doris-cloud-mysql-lb"
        )
        assert lb_svc["spec"]["selector"] == {
            "app.doris.disaggregated.cluster": "doris-cloud",
            "app.doris.disaggregated.ownerreference/name": "doris-cloud",
            "app.doris.disaggregated.type": "fe",
        }
        assert "app.kubernetes.io/instance" not in lb_svc["spec"]["selector"]
        assert "app.kubernetes.io/component" not in lb_svc["spec"]["selector"]

        job = next(d for d in docs if d.get("kind") == "Job")
        job_script = job["spec"]["template"]["spec"]["containers"][0]["command"][2]
        assert 'FE_HOST="doris-cloud-fe.analytics-ns.svc.cluster.local"' in job_script

        fe_cm = next(
            d for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "fe-configmap"
        )
        assert fe_cm["metadata"]["namespace"] == "analytics-ns"
        fe_conf = fe_cm["data"]["fe.conf"]
        assert "JAVA_OPTS_FOR_JDK_17" in fe_conf
        assert "-Xms3072m" in fe_conf
        assert "-Xmx3072m" in fe_conf
        assert "enable_fqdn_mode=true" in fe_conf
        assert "-Xmx8192m" not in fe_conf

        app = next(d for d in docs if d.get("kind") == "Application")
        assert {
            "group": "",
            "kind": "ConfigMap",
            "name": "fe-configmap",
            "jsonPointers": ["/data"],
        } in app["spec"]["ignoreDifferences"]


@pytest.mark.asyncio
async def test_doris_poller_decoupled_counts(mock_service_dependencies):
    """Test DorisPoller checks FE, MS, CG, and FDB pods in decoupled mode."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=21,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        compute_group_name="cg1",
        fe_replicas=1,
        be_replicas=2,
        ms_replicas=1,
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisPlatformState(platform_id=21, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "sync": {"status": "Synced"},
            "health": {"status": "Healthy"},
        }
    }

    pods = [
        _make_mock_pod("doris-cloud-fe-0", ready=True),
        _make_mock_pod("doris-cloud-ms-0", ready=True),
        _make_mock_pod("doris-cloud-cg1-0", ready=True),
        _make_mock_pod("doris-cloud-cg1-1", ready=True),
    ]
    mock_core_v1 = MagicMock()
    mock_pod_list = MagicMock()
    mock_pod_list.items = pods
    mock_core_v1.list_namespaced_pod.return_value = mock_pod_list
    mock_core_v1.read_namespaced_service.side_effect = Exception("not found")
    mock_node_list = MagicMock()
    mock_node_list.items = []
    mock_core_v1.list_node.return_value = mock_node_list

    with (
        patch("citadel.platform_service.doris.poller.config.load_incluster_config"),
        patch("citadel.platform_service.doris.poller.client.ApiClient"),
        patch("citadel.platform_service.doris.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.doris.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = DorisPoller(svc, model)
        await poller.poll()

    assert state.status == "online"
    assert "FE 1/1" in state.message
    assert "MS 1/1" in state.message
    assert "CG 2/2" in state.message


@pytest.mark.asyncio
async def test_doris_poller_decoupled_fallback_uris(mock_service_dependencies):
    """Test DorisPoller uses decoupled -fe service name for internal fallback URIs."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=24,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisPlatformState(platform_id=24, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain=None))

    with patch("asyncio.to_thread") as mock_thread:
        mock_thread.return_value = (
            "online",
            "Sync: Synced, Health: Healthy | Pods: FE 3/3, MS 1/1, CG 3/3",
            {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}, "load_balancer_ips": []},
            [],
            [],
        )
        poller = DorisPoller(svc, model)
        await poller.poll()

    assert state.query_uri == "mysql://root:supersecret123@doris-cloud-fe.default.svc.cluster.local:9030"
    assert state.fe_http_uri == "http://doris-cloud-fe.default.svc.cluster.local:8030"


@pytest.mark.asyncio
async def test_doris_overview_spec_coupled_and_decoupled(mock_service_dependencies):
    """Test overview_spec returns accurate service names for coupled and decoupled modes."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    coupled = DorisPlatform(name="doris-coupled", title="Coupled", project_id=1, deployment_mode="coupled")
    coupled_spec = await svc.overview_spec(coupled)
    assert "doris-coupled-fe-service" in coupled_spec.service_names
    assert "doris-coupled-fe-internal" in coupled_spec.service_names
    assert "doris-coupled-be-service" in coupled_spec.service_names
    assert "doris-coupled-be-internal" in coupled_spec.service_names
    assert "doris-coupled-mysql-lb" in coupled_spec.service_names

    decoupled = DorisPlatform(
        name="doris-dec",
        title="Decoupled",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=1,
        s3_storage_id=1,
        s3_location="s3://bucket/prefix",
        compute_group_name="cg1",
    )
    dec_spec = await svc.overview_spec(decoupled)
    assert "doris-dec-fe" in dec_spec.service_names
    assert "doris-dec-fe-internal" in dec_spec.service_names
    assert "doris-dec-ms" in dec_spec.service_names
    assert "doris-dec-cg1" in dec_spec.service_names
    assert "doris-dec-cg1-external" in dec_spec.service_names
    assert "doris-dec-mysql-lb" in dec_spec.service_names
    assert "doris-dec-fe-service" not in dec_spec.service_names
    assert "doris-dec-ms-service" not in dec_spec.service_names


@pytest.mark.asyncio
async def test_doris_nullable_orm_fields_render_manifests(mock_service_dependencies):
    """Test manifest rendering backfills legacy NULL ORM columns for both modes."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    coupled = DorisPlatform(name="doris-null-c", title="Null C", project_id=1, deployment_mode="coupled")
    coupled.fe_jvm_xms_gb = None
    coupled.fe_jvm_xmx_gb = None
    coupled.fe_jvm_extra_opts = None
    coupled.be_mem_limit_pct = None
    coupled.be_max_compaction_threads = None
    coupled_manifests = await svc.render_manifests(coupled)
    assert "-Xms3072m" in coupled_manifests
    assert "-Xmx3072m" in coupled_manifests
    assert "mem_limit = 80%" in coupled_manifests
    assert "max_compaction_threads = 4" in coupled_manifests

    decoupled = DorisPlatform(
        name="doris-null-d",
        title="Null D",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=1,
        s3_storage_id=1,
        s3_location="s3://bucket/prefix",
    )
    decoupled.fe_jvm_xms_gb = None
    decoupled.fe_jvm_xmx_gb = None
    decoupled.fe_jvm_extra_opts = None
    decoupled.be_mem_limit_pct = None
    decoupled.be_max_compaction_threads = None

    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA",
        secret_key=encrypt_password("SEC"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock()
    mock_fdb_model.name = "fdb-1"
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="p1-ns"),
    )
    with (
        patch("citadel.platform_service.doris.service.S3StorageService.get_service", new=AsyncMock(return_value=mock_s3_svc)),
        patch("citadel.platform_service.doris.service.FoundationDBPlatformService.get_service", new=AsyncMock(return_value=mock_fdb_svc)),
    ):
        decoupled_manifests = await svc.render_manifests(decoupled)
    assert "-Xms3072m" in decoupled_manifests
    assert "-Xmx3072m" in decoupled_manifests


@pytest.mark.asyncio
async def test_doris_decoupled_requires_stack_0_2_0(mock_service_dependencies):
    """Test that decoupled mode is rejected on stack < 0.2.0 and allowed on >= 0.2.0."""
    from citadel.fw.exc import FieldValidationError

    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        id=22,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        deployment_mode="decoupled",
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
    )

    # Stack 0.1.2 should be rejected
    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.1.2"))
    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_decoupled_stack_version(model)
    assert "0.2.0 or higher" in str(excinfo.value)

    # Stack 0.2.0 should be allowed
    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.2.0"))
    await svc._validate_decoupled_stack_version(model)

    # Coupled mode should be allowed on 0.1.2
    coupled_model = DorisPlatform(
        id=23,
        name="doris-coupled",
        title="Doris Coupled",
        project_id=1,
        deployment_mode="coupled",
    )
    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.1.2"))
    await svc._validate_decoupled_stack_version(coupled_model)


@pytest.mark.asyncio
async def test_doris_per_component_affinity(mock_service_dependencies):
    """Test per-component cluster_role and deployment_method generate component-scoped affinity."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform.model_validate(
        {
            "id": 25,
            "name": "doris-aff",
            "title": "Doris Aff",
            "project_id": 1,
            "deployment_mode": "coupled",
            "fe_cluster_role": "fe-nodes",
            "fe_deployment_method": "require_different_nodes",
            "be_cluster_role": "be-nodes",
            "be_deployment_method": "prefer_different_nodes",
        }
    )
    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    vars_dict = await svc.template_vars(model)
    assert "node-role.kubernetes.io/fe-nodes" in vars_dict["fe_affinity_yaml"]
    assert "app.doris.cluster" in vars_dict["fe_affinity_yaml"]
    assert "app.kubernetes.io/component" in vars_dict["fe_affinity_yaml"]
    assert "fe" in vars_dict["fe_affinity_yaml"]
    assert "app.kubernetes.io/instance" not in vars_dict["fe_affinity_yaml"]
    assert "node-role.kubernetes.io/be-nodes" in vars_dict["be_affinity_yaml"]
    assert "app.doris.cluster" in vars_dict["be_affinity_yaml"]
    assert "app.kubernetes.io/component" in vars_dict["be_affinity_yaml"]
    assert "be" in vars_dict["be_affinity_yaml"]
    assert "app.kubernetes.io/instance" not in vars_dict["be_affinity_yaml"]
    assert "fe-nodes" not in vars_dict["be_affinity_yaml"]

    decoupled = DorisPlatform.model_validate(
        {
            "id": 26,
            "name": "doris-dec-aff",
            "title": "Doris Dec Aff",
            "project_id": 1,
            "deployment_mode": "decoupled",
            "platform_fdb_id": 1,
            "s3_storage_id": 1,
            "s3_location": "s3://bucket/prefix",
            "compute_group_name": "cg_fast",
            "fe_deployment_method": "require_different_nodes",
            "be_deployment_method": "prefer_different_nodes",
            "ms_deployment_method": "prefer_different_nodes",
        }
    )
    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA",
        secret_key=encrypt_password("SEC"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock()
    mock_fdb_model.name = "fdb-1"
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="p1-ns"),
    )
    with (
        patch("citadel.platform_service.doris.service.S3StorageService.get_service", new=AsyncMock(return_value=mock_s3_svc)),
        patch("citadel.platform_service.doris.service.FoundationDBPlatformService.get_service", new=AsyncMock(return_value=mock_fdb_svc)),
    ):
        dec_vars = await svc.template_vars(decoupled)
    assert "app.doris.disaggregated.cluster" in dec_vars["fe_affinity_yaml"]
    assert "app.doris.disaggregated.type" in dec_vars["fe_affinity_yaml"]
    assert "app.doris.disaggregated.cluster" in dec_vars["be_affinity_yaml"]
    assert "app.doris.disaggregated.cg-uniqueid" in dec_vars["be_affinity_yaml"]
    assert "cg_fast" in dec_vars["be_affinity_yaml"]
    assert "app.doris.disaggregated.type" in dec_vars["ms_affinity_yaml"]
    assert "app.kubernetes.io/instance" not in dec_vars["fe_affinity_yaml"]
