# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import Request
from pydantic import ValidationError
from citadel.fw.model import AsyncSession
from citadel.platform_service.foundationdb import (
    FoundationDBPlatform,
    FoundationDBPlatformService,
    FoundationDBPlatformState,
    FoundationDBPoller,
)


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
    assert "chart: doris-foundationdb" in manifests
    assert "cluster_controller: 1" in manifests
    assert "log: 3" in manifests
    assert "storage: 2" in manifests
    assert "stateless: 1" in manifests
    assert 'storage: "20Gi"' in manifests


@pytest.mark.asyncio
async def test_foundationdb_poller(mock_service_dependencies):
    """Test FoundationDBPoller reads FoundationDBCluster health and connectionString."""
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
    assert state.connection_string == "fdb_shared:secret@fdb-shared-log:4501"
    assert "ProcessGroups: 7/7" in state.message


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
