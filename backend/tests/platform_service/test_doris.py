# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
import yaml
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import Request
from pydantic import ValidationError
from citadel.config import settings
from citadel.crypto import encrypt_password
from citadel.platform_service.doris import (
    DorisPlatform,
    DorisPlatformService,
    DorisPlatformState,
    router as doris_router,
)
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


def _make_mock_pod(name: str, phase: str = "Running", ready: bool = True) -> MagicMock:
    """Create a mock Kubernetes pod object for Doris poller tests."""
    pod = MagicMock()
    pod.metadata.name = name
    pod.status.phase = phase
    container_status = MagicMock()
    container_status.ready = ready
    pod.status.container_statuses = [container_status]
    return pod


def test_doris_resource_defaults():
    """Test default values for coupled Doris platform model."""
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
    assert model.be_mem_limit_pct == 80
    assert model.be_max_compaction_threads == 4
    assert not hasattr(model, "deployment_mode")
    assert not hasattr(model, "ms_replicas")
    assert not hasattr(model, "platform_fdb_id")
    assert not hasattr(model, "enable_fe_backup")
    assert model.admin_password is not None
    assert len(model.admin_password) >= 16
    assert model.operator_password is not None
    assert len(model.operator_password) >= 16


def test_doris_cpu_validation():
    """Test that FE and BE CPU request cannot exceed limits."""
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


def test_doris_router_excludes_disaggregated_routes():
    """Verify coupled Doris router excludes inline backup/restore and disaggregated routes."""
    route_paths = {route.path for route in doris_router.routes}
    assert "/platform/doris/{id}/_backups" not in route_paths
    assert "/platform/doris/{id}/_backups/{backup_id}" not in route_paths
    assert "/platform/doris/{id}/_databases" in route_paths
    assert "/platform/doris/{id}/_restore" not in route_paths
    assert "/platform/doris/{id}/_restore-resume" not in route_paths
    assert "/platform/doris/{id}/_switch-fdb" not in route_paths
    assert "/platform/doris/{id}/_dr-resume" not in route_paths


@pytest.mark.asyncio
async def test_doris_template_vars(mock_service_dependencies):
    """Test that template_vars generates expected template values for coupled Doris."""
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
    """Test rendering Kubernetes manifests for coupled Doris."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    model = DorisPlatform(
        name="doris-main",
        title="Doris Main",
        project_id=1,
    )

    svc._resolve_namespace = AsyncMock(return_value="proj1")
    mock_project = MagicMock(
        title="Project One",
        ingress_domain="apps.example.com",
        k8s_cluster_id=None,
    )
    mock_project.name = "proj1"
    svc.project = AsyncMock(return_value=mock_project)

    manifests = await svc.render_manifests(model)
    docs = [d for d in yaml.safe_load_all(manifests) if d]
    assert "kind: Application" in manifests
    assert "kind: Certificate" in manifests
    assert "kind: Secret" in manifests
    assert "kind: Service" in manifests
    assert "kind: HTTPRoute" in manifests
    assert "kind: BackendTLSPolicy" in manifests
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
    assert not any(d.get("kind") == "CronJob" for d in docs)

    cert = next(d for d in docs if d.get("kind") == "Certificate")
    assert cert["metadata"]["name"] == "doris-main-tls"
    assert cert["metadata"]["namespace"] == "proj1"
    assert cert["spec"]["secretName"] == "doris-main-tls"
    assert cert["spec"]["issuerRef"] == {
        "name": "proj1-selfsigned-issuer",
        "kind": "Issuer",
        "group": "cert-manager.io",
    }
    assert "doris-main-fe-service.proj1.svc.cluster.local" in cert["spec"]["dnsNames"]
    assert "doris-main-fe-https.proj1.svc.cluster.local" in cert["spec"]["dnsNames"]
    assert "doris-main.apps.example.com" in cert["spec"]["dnsNames"]
    assert cert["spec"]["keystores"]["jks"]["create"] is True
    assert cert["spec"]["keystores"]["jks"]["passwordSecretRef"] == {
        "name": "doris-main-tls-passwords",
        "key": "jks-password",
    }
    assert cert["spec"]["keystores"]["pkcs12"]["create"] is True
    assert cert["spec"]["keystores"]["pkcs12"]["passwordSecretRef"] == {
        "name": "doris-main-tls-passwords",
        "key": "pkcs12-password",
    }

    tls_pw_secret = next(
        d
        for d in docs
        if d.get("kind") == "Secret" and d["metadata"]["name"] == "doris-main-tls-passwords"
    )
    assert "jks-password" in tls_pw_secret["data"]
    assert "pkcs12-password" in tls_pw_secret["data"]

    https_svc = next(
        d
        for d in docs
        if d.get("kind") == "Service" and d["metadata"]["name"] == "doris-main-fe-https"
    )
    assert https_svc["spec"]["type"] == "ClusterIP"
    assert https_svc["spec"]["ports"] == [
        {"name": "https", "port": 8443, "targetPort": 8443, "protocol": "TCP"}
    ]
    assert https_svc["spec"]["selector"] == {
        "app.doris.ownerreference/name": "doris-main-fe",
        "app.kubernetes.io/component": "fe",
    }

    route = next(d for d in docs if d.get("kind") == "HTTPRoute")
    assert route["spec"]["rules"][0]["backendRefs"][0] == {
        "name": "doris-main-fe-https",
        "port": 8443,
    }

    tls_policy = next(d for d in docs if d.get("kind") == "BackendTLSPolicy")
    assert tls_policy["metadata"]["name"] == "doris-main-tls-policy"
    assert tls_policy["spec"]["targetRefs"] == [
        {"group": "", "kind": "Service", "name": "doris-main-fe-https"}
    ]
    assert (
        tls_policy["spec"]["validation"]["hostname"]
        == "doris-main.apps.example.com"
    )
    assert tls_policy["spec"]["validation"]["caCertificateRefs"] == [
        {"group": "", "kind": "Secret", "name": "doris-main-tls"}
    ]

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
    assert vals["feSpec"]["secrets"] == [
        {"secretName": "doris-main-tls", "mountPath": "/etc/doris/tls"}
    ]
    fe_conf = vals["feSpec"]["configMap"]["fe.conf"]
    assert "JAVA_OPTS_FOR_JDK_17" in fe_conf
    assert "-Xms3072m" in fe_conf
    assert "-Xmx3072m" in fe_conf
    assert "enable_https = true" in fe_conf
    assert "https_port = 8443" in fe_conf
    assert "key_store_path = /etc/doris/tls/keystore.jks" in fe_conf
    assert "key_store_type = JKS" in fe_conf
    assert "key_store_alias = certificate" in fe_conf
    assert "enable_ssl = true" in fe_conf
    assert "mysql_ssl_default_server_certificate = /etc/doris/tls/keystore.p12" in fe_conf
    assert "mysql_ssl_default_ca_certificate = /etc/doris/tls/truststore.p12" in fe_conf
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

        mock_thread.return_value = (
            "online",
            "Sync: Synced, Health: Healthy | Pods: FE 3/3, BE 3/3",
            {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
            [],
            [{"hostname": "node1", "ipv4": "192.168.1.100", "ipv6": None}],
        )
        await poller.poll()
        assert state.query_uri == "mysql://root:supersecret123@doris-test-fe-service.default.svc.cluster.local:9030"

        svc.project = AsyncMock(return_value=MagicMock(ingress_domain=None))
        await poller.poll()
        assert (
            state.fe_http_uri
            == "https://doris-test-fe-https.default.svc.cluster.local:8443"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "argo_health,fe_replicas,be_replicas,fe_ready_count,be_ready_count,expected_status",
    [
        ("Healthy", 3, 3, 0, 0, "pending"),
        ("Healthy", 3, 3, 3, 2, "pending"),
        ("Healthy", 3, 3, 2, 3, "pending"),
        ("Healthy", 3, 3, 3, 3, "online"),
        ("Healthy", 1, 2, 1, 2, "online"),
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


@pytest.mark.asyncio
async def test_doris_overview_spec_coupled(mock_service_dependencies):
    """Test overview_spec returns coupled FE/BE service names."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    coupled = DorisPlatform(name="doris-coupled", title="Coupled", project_id=1)
    coupled_spec = await svc.overview_spec(coupled)
    assert "doris-coupled-fe-service" in coupled_spec.service_names
    assert "doris-coupled-fe-internal" in coupled_spec.service_names
    assert "doris-coupled-be-service" in coupled_spec.service_names
    assert "doris-coupled-be-internal" in coupled_spec.service_names
    assert "doris-coupled-mysql-lb" in coupled_spec.service_names


@pytest.mark.asyncio
async def test_doris_nullable_orm_fields_render_manifests(mock_service_dependencies):
    """Test manifest rendering backfills legacy NULL ORM columns for coupled Doris."""
    request, session = mock_service_dependencies
    svc = DorisPlatformService(request, session)

    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    coupled = DorisPlatform(name="doris-null-c", title="Null C", project_id=1)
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
