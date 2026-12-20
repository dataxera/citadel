# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from kubernetes.client.rest import ApiException

from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.k8s_cluster.service import K8sClusterService, extract_pod_info
from citadel.service.k8s_cluster.views import list_pods_view


def _make_pod(
    name: str,
    namespace: str = "default",
    phase: str = "Running",
    ready: bool = True,
    restarts: int = 0,
    node_name: str = "worker-1",
    pod_ip: str = "10.0.0.1",
    deletion_timestamp: datetime | None = None,
    waiting_reason: str | None = None,
):
    """Build a mock Kubernetes V1Pod object for testing."""
    waiting = SimpleNamespace(reason=waiting_reason) if waiting_reason else None
    state = SimpleNamespace(waiting=waiting, terminated=None)
    cs = SimpleNamespace(ready=ready, restart_count=restarts, state=state)
    container = SimpleNamespace(
        resources=SimpleNamespace(
            requests={"cpu": "250m", "memory": "512Mi"},
            limits={"cpu": "1", "memory": "1Gi"},
        )
    )
    return SimpleNamespace(
        metadata=SimpleNamespace(
            name=name,
            namespace=namespace,
            creation_timestamp=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
            deletion_timestamp=deletion_timestamp,
        ),
        spec=SimpleNamespace(node_name=node_name, containers=[container]),
        status=SimpleNamespace(
            phase=phase,
            pod_ip=pod_ip,
            container_statuses=[cs],
        ),
    )


def _make_cluster() -> K8sCluster:
    """Create a minimal K8sCluster instance for unit testing."""
    return K8sCluster(
        id=1,
        name="prod-cluster",
        type=K8sClusterType.IN_CLUSTER,
    )


def test_extract_pod_info_includes_namespace_and_fields():
    """Verify extract_pod_info normalizes namespace, status, readiness, and resources."""
    pod = _make_pod(
        name="pg-0",
        namespace="data-core",
        phase="Pending",
        ready=False,
        restarts=3,
        node_name="node-a",
        pod_ip="10.244.1.5",
        waiting_reason="ContainerCreating",
    )
    info = extract_pod_info(pod)
    assert info["name"] == "pg-0"
    assert info["namespace"] == "data-core"
    assert info["phase"] == "Pending"
    assert info["status_reason"] == "ContainerCreating"
    assert info["ready"] == "0/1"
    assert info["ready_containers"] == 0
    assert info["total_containers"] == 1
    assert info["restarts"] == 3
    assert info["node_name"] == "node-a"
    assert info["pod_ip"] == "10.244.1.5"
    assert info["created_at"] == "2026-12-01T12:00:00+00:00"
    assert info["cpu_requested_cores"] == 0.25
    assert info["cpu_limit_cores"] == 1.0
    assert info["memory_requested_gib"] == 0.5
    assert info["memory_limit_gib"] == 1.0


@pytest.mark.asyncio
async def test_list_pods_returns_all_pods_and_sorted_namespaces():
    """Verify list_pods returns pods sorted by (namespace, name) and sorted namespaces."""
    cluster = _make_cluster()
    svc = K8sClusterService(request=MagicMock(), session=MagicMock())

    core_v1 = MagicMock()
    core_v1.list_pod_for_all_namespaces.return_value = SimpleNamespace(
        items=[
            _make_pod("web-1", namespace="apps"),
            _make_pod("db-0", namespace="data"),
            _make_pod("api-0", namespace="apps"),
        ]
    )
    core_v1.list_namespace.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(metadata=SimpleNamespace(name="kube-system")),
            SimpleNamespace(metadata=SimpleNamespace(name="data")),
            SimpleNamespace(metadata=SimpleNamespace(name="apps")),
        ]
    )

    with patch.object(svc, "_get_core_v1_client", return_value=core_v1):
        result = await svc.list_pods(cluster)

    assert [(p["namespace"], p["name"]) for p in result["pods"]] == [
        ("apps", "api-0"),
        ("apps", "web-1"),
        ("data", "db-0"),
    ]
    assert result["namespaces"] == ["apps", "data", "kube-system"]


@pytest.mark.asyncio
async def test_list_pods_filters_by_namespace_while_preserving_all_namespaces():
    """Verify list_pods filters returned pods to the requested namespace."""
    cluster = _make_cluster()
    svc = K8sClusterService(request=MagicMock(), session=MagicMock())

    core_v1 = MagicMock()
    core_v1.list_pod_for_all_namespaces.return_value = SimpleNamespace(
        items=[
            _make_pod("web-1", namespace="apps"),
            _make_pod("db-0", namespace="data"),
        ]
    )
    core_v1.list_namespace.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(metadata=SimpleNamespace(name="apps")),
            SimpleNamespace(metadata=SimpleNamespace(name="data")),
            SimpleNamespace(metadata=SimpleNamespace(name="empty-ns")),
        ]
    )

    with patch.object(svc, "_get_core_v1_client", return_value=core_v1):
        result = await svc.list_pods(cluster, namespace="data")

    assert [(p["namespace"], p["name"]) for p in result["pods"]] == [("data", "db-0")]
    assert result["namespaces"] == ["apps", "data", "empty-ns"]


@pytest.mark.asyncio
async def test_list_pods_falls_back_to_pod_namespaces_when_list_namespace_fails():
    """Verify list_pods derives namespaces from pods if list_namespace raises ApiException."""
    cluster = _make_cluster()
    svc = K8sClusterService(request=MagicMock(), session=MagicMock())

    core_v1 = MagicMock()
    core_v1.list_pod_for_all_namespaces.return_value = SimpleNamespace(
        items=[
            _make_pod("web-1", namespace="apps"),
            _make_pod("db-0", namespace="data"),
        ]
    )
    core_v1.list_namespace.side_effect = ApiException(status=403, reason="Forbidden")

    with patch.object(svc, "_get_core_v1_client", return_value=core_v1):
        result = await svc.list_pods(cluster)

    assert len(result["pods"]) == 2
    assert result["namespaces"] == ["apps", "data"]


@pytest.mark.asyncio
async def test_list_pods_view_delegates_and_maps_api_errors():
    """Verify list_pods_view returns service payload and converts ApiException to HTTPException."""
    cluster = _make_cluster()
    svc = MagicMock(spec=K8sClusterService)
    svc.get = AsyncMock(return_value=cluster)
    svc.list_pods = AsyncMock(
        return_value={"pods": [{"name": "db-0", "namespace": "data"}], "namespaces": ["data"]}
    )

    res = await list_pods_view(id=1, namespace="data", svc=svc)
    assert res == {"pods": [{"name": "db-0", "namespace": "data"}], "namespaces": ["data"]}
    svc.list_pods.assert_awaited_once_with(model=cluster, namespace="data")

    svc.list_pods = AsyncMock(side_effect=ApiException(status=500, reason="Internal Error"))
    with pytest.raises(HTTPException) as exc_info:
        await list_pods_view(id=1, namespace=None, svc=svc)
    assert exc_info.value.status_code == 502
