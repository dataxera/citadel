# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import Request
from pydantic import ValidationError
from citadel.config import settings
from citadel.crypto import decrypt_password, encrypt_password, generate_fernet_key
from citadel.fw.model import AsyncSession
from citadel.platform_service.foundationdb import (
    FoundationDBPlatform,
    FoundationDBPlatformService,
    FoundationDBPlatformState,
    FoundationDBPoller,
)
from citadel.platform_service.foundationdb.state import FoundationDBState


@pytest.fixture
def mock_service_dependencies():
    """Provides mock request and session objects for FoundationDB service tests."""
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    session.add = MagicMock()
    return request, session


def test_foundationdb_defaults_and_validation():
    """Test default values and validation for FoundationDBPlatform."""
    model = FoundationDBPlatform(name="fdb-main", title="FDB Main", project_id=1)
    assert model.redundancy_mode == "double"
    assert model.cluster_controller_count == 3
    assert model.log_count == 3
    assert model.storage_count == 3
    assert model.stateless_count == 1
    assert model.storage_size == "10Gi"
    assert model.log_storage_size == "10Gi"
    assert model.controller_cpu_request == 0.25
    assert model.controller_cpu_limit == 0.5
    assert model.log_cpu_request == 0.5
    assert model.log_cpu_limit == 1.0
    assert model.storage_cpu_request == 0.5
    assert model.storage_cpu_limit == 1.0
    assert model.stateless_cpu_request == 0.5
    assert model.stateless_cpu_limit == 1.0

    # Invalid redundancy_mode == single
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "redundancy_mode": "single",
            }
        )

    # Invalid log_count < 3
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "log_count": 1,
            }
        )

    # Invalid storage_count < 2
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "storage_count": 1,
            }
        )

    # Invalid stateless_count == 0
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "stateless_count": 0,
            }
        )

    # Invalid Storage CPU request > limit
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "storage_cpu_request": 4.0,
                "storage_cpu_limit": 2.0,
            }
        )

    # Invalid Log Memory request > limit
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "log_mem_request": 8.0,
                "log_mem_limit": 4.0,
            }
        )


@pytest.mark.asyncio
async def test_foundationdb_render_manifests(mock_service_dependencies):
    """Test rendering FoundationDB ArgoCD Application manifest."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform(
        id=1,
        name="fdb-shared",
        title="FDB Shared",
        project_id=1,
        redundancy_mode="double",
        cluster_controller_count=1,
        log_count=3,
        storage_count=2,
        stateless_count=1,
        storage_size="20Gi",
    )
    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com")
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    manifests = await svc.render_manifests(model)
    assert "kind: Application" in manifests
    assert "name: fdb-shared" in manifests
    assert "chart: foundationdb" in manifests
    assert "cluster_controller: 1" in manifests
    assert "log: 3" in manifests
    assert "storage: 2" in manifests
    assert "stateless: 1" in manifests
    assert 'storageSize: "20Gi"' in manifests
    assert 'storageSize: "10Gi"' in manifests
    assert "sidecarImage:" in manifests
    assert "foundationdb-kubernetes-sidecar" in manifests


@pytest.mark.asyncio
async def test_foundationdb_render_manifests_locks_stack_versions(test_stack, test_stack_session):
    """Test FoundationDB resolves chart and main/sidecar images from test_stack."""
    request = MagicMock(spec=Request)
    svc = FoundationDBPlatformService(request, test_stack_session)

    model = FoundationDBPlatform(
        id=10,
        name="fdb-locked",
        title="FDB Locked",
        project_id=1,
    )
    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com")
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")
    svc._resolve_cluster_stack = AsyncMock(return_value=test_stack)
    svc._resolve_trusted_certs_pem = AsyncMock(return_value=[])

    manifests = await svc.render_manifests(model)
    assert "repoURL: https://test.example.com/foundationdb" in manifests
    assert "chart: foundationdb" in manifests
    assert "targetRevision: 0.99.0" in manifests
    assert 'repository: "test.registry/foundationdb"' in manifests
    assert 'tag: "7.1.99"' in manifests
    assert 'repository: "test.registry/foundationdb-kubernetes-sidecar"' in manifests
    assert 'tag: "7.1.99-1"' in manifests


@pytest.mark.asyncio
async def test_foundationdb_restart_service_patches_cr(mock_service_dependencies):
    """Test restart_service patches the FoundationDBCluster CR podTemplate annotation."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    model = FoundationDBPlatform(id=11, name="fdb-restart", title="FDB Restart", project_id=1)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_custom_api = MagicMock()
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch(
            "citadel.platform_service.foundationdb.service.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
    ):
        result = await svc.restart_service(model)

    assert result == {"status": "success", "restarted": ["FoundationDBCluster/fdb-restart"]}
    mock_custom_api.patch_namespaced_custom_object.assert_called_once()
    call_kwargs = mock_custom_api.patch_namespaced_custom_object.call_args.kwargs
    assert call_kwargs["group"] == "apps.foundationdb.org"
    assert call_kwargs["version"] == "v1beta2"
    assert call_kwargs["plural"] == "foundationdbclusters"
    assert call_kwargs["namespace"] == "analytics-ns"
    assert call_kwargs["name"] == "fdb-restart"
    annotations = call_kwargs["body"]["spec"]["processes"]["general"]["podTemplate"]["metadata"]["annotations"]
    assert "kubectl.kubernetes.io/restartedAt" in annotations


@pytest.mark.asyncio
async def test_foundationdb_poller(mock_service_dependencies, monkeypatch):
    """Test FoundationDBPoller reads FoundationDBCluster health and encrypts connectionString."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform(id=2, name="fdb-shared", title="FDB Shared", project_id=1)
    state = FoundationDBPlatformState(platform_id=2, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = [
        {"status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}},
        {
            "status": {
                "health": {"healthy": True},
                "desiredProcessGroups": 7,
                "reconciledProcessGroups": 7,
                "connectionString": "fdb_shared:secret@fdb-shared-log:4501",
            }
        },
    ]

    with (
        patch("citadel.platform_service.foundationdb.poller.config.load_incluster_config"),
        patch("citadel.platform_service.foundationdb.poller.client.ApiClient"),
        patch(
            "citadel.platform_service.foundationdb.poller.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
        patch("citadel.platform_service.foundationdb.poller.client.CoreV1Api"),
    ):
        poller = FoundationDBPoller(svc, model)
        await poller.poll()

    assert state.status == "online"
    assert state.config_map_name == "fdb-shared-config"
    assert state.namespace == "analytics-ns"
    assert state.connection_string is not None
    assert state.connection_string != "fdb_shared:secret@fdb-shared-log:4501"
    assert "secret" not in state.connection_string
    assert decrypt_password(state.connection_string) == "fdb_shared:secret@fdb-shared-log:4501"
    assert "ProcessGroups: 7/7" in state.message


@pytest.mark.asyncio
async def test_foundationdb_state_decrypts_connection_string(mock_service_dependencies, monkeypatch):
    """Test FoundationDBState.get decrypts connection_string and handles legacy plaintext."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    model = FoundationDBPlatform(id=2, name="fdb-shared", title="FDB Shared", project_id=1)

    encrypted = encrypt_password("fdb_shared:secret@fdb-shared-log:4501")
    state = FoundationDBPlatformState(
        platform_id=2,
        active=True,
        namespace="analytics-ns",
        config_map_name="fdb-shared-config",
        connection_string=encrypted,
    )
    svc.platform_state = AsyncMock(return_value=state)
    svc.get_argocd_url = AsyncMock(return_value=None)

    result = await FoundationDBState(model, svc).get()
    assert result["connection_string"] == "fdb_shared:secret@fdb-shared-log:4501"

    # Legacy/plaintext fallback should not raise
    state.connection_string = "legacy_plain:pw@fdb:4501"
    legacy_result = await FoundationDBState(model, svc).get()
    assert legacy_result["connection_string"] == "legacy_plain:pw@fdb:4501"


@pytest.mark.asyncio
async def test_foundationdb_per_component_placement(mock_service_dependencies):
    """Test per-component cluster_role and deployment_method generate scoped affinity."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform.model_validate(
        {
            "id": 3,
            "name": "fdb-aff",
            "title": "FDB Aff",
            "project_id": 1,
            "controller_cluster_role": "ctrl-nodes",
            "controller_deployment_method": "require_different_nodes",
            "log_cluster_role": "log-nodes",
            "log_deployment_method": "prefer_different_nodes",
            "storage_cluster_role": "storage-nodes",
            "storage_deployment_method": "prefer_different_zones",
            "stateless_cluster_role": "stateless-nodes",
            "stateless_deployment_method": "prefer_same_node",
        }
    )
    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    vars_dict = await svc.template_vars(model)
    assert "node-role.kubernetes.io/ctrl-nodes" in vars_dict["controller_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: cluster_controller" in vars_dict["controller_affinity_yaml"]
    assert "node-role.kubernetes.io/log-nodes" in vars_dict["log_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: log" in vars_dict["log_affinity_yaml"]
    assert "node-role.kubernetes.io/storage-nodes" in vars_dict["storage_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: storage" in vars_dict["storage_affinity_yaml"]
    assert "node-role.kubernetes.io/stateless-nodes" in vars_dict["stateless_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: stateless" in vars_dict["stateless_affinity_yaml"]
