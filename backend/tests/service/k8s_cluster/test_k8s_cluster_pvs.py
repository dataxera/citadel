# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.config import settings
from citadel.service.k8s_cluster.model import (
    K8sCluster,
    K8sClusterStatus,
    K8sClusterType,
)
from citadel.service.k8s_cluster.service import (
    K8sClusterService,
    VolumeInUseError,
    build_pvc_node_map,
    build_pvc_pod_map,
    build_pvcs_details,
    build_pvs_details,
    format_k8s_storage_quantity,
    query_prometheus_volume_stats,
)
from citadel.service.k8s_cluster.state import K8sClusterState


def _make_pv(
    name: str,
    storage_class: str = "openebs-lvm",
    capacity: str = "20Gi",
    phase: str = "Bound",
    reclaim_policy: str = "Delete",
    access_modes: list[str] | None = None,
    claim_namespace: str | None = "proj-analytics",
    claim_name: str | None = "data-pg-0",
    node_name: str | None = "worker-1",
    created_at: datetime | None = None,
):
    """Build a mock Kubernetes V1PersistentVolume object for testing."""
    claim_ref = (
        SimpleNamespace(namespace=claim_namespace, name=claim_name)
        if claim_namespace and claim_name
        else None
    )
    node_affinity = None
    if node_name:
        node_affinity = SimpleNamespace(
            required=SimpleNamespace(
                node_selector_terms=[
                    SimpleNamespace(
                        match_expressions=[
                            SimpleNamespace(
                                key="kubernetes.io/hostname",
                                operator="In",
                                values=[node_name],
                            )
                        ]
                    )
                ]
            )
        )

    return SimpleNamespace(
        metadata=SimpleNamespace(
            name=name,
            creation_timestamp=created_at
            or datetime(2026, 9, 1, 8, 0, 0, tzinfo=timezone.utc),
        ),
        spec=SimpleNamespace(
            storage_class_name=storage_class,
            capacity={"storage": capacity} if capacity else {},
            persistent_volume_reclaim_policy=reclaim_policy,
            access_modes=access_modes if access_modes is not None else ["ReadWriteOnce"],
            claim_ref=claim_ref,
            node_affinity=node_affinity,
        ),
        status=SimpleNamespace(phase=phase),
    )


def test_build_pvs_details_with_and_without_telemetry():
    """build_pvs_details extracts PV metadata, node affinity, and merges Prometheus volume stats."""
    pvs = [
        _make_pv(
            name="pvc-111",
            storage_class="openebs-lvm",
            capacity="20Gi",
            phase="Bound",
            claim_namespace="proj-a",
            claim_name="pg-data-0",
            node_name="node-1",
        ),
        _make_pv(
            name="pvc-222",
            storage_class="local-path",
            capacity="50Gi",
            phase="Released",
            reclaim_policy="Retain",
            claim_namespace="proj-b",
            claim_name="kafka-data-0",
            node_name="node-2",
        ),
        _make_pv(
            name="pvc-333",
            storage_class="openebs-lvm",
            capacity="10Gi",
            phase="Available",
            claim_namespace=None,
            claim_name=None,
            node_name=None,
        ),
    ]

    volume_stats = {
        ("proj-a", "pg-data-0"): {
            "used_bytes": 5 * 1024**3,
            "capacity_bytes": 20 * 1024**3,
            "available_bytes": 15 * 1024**3,
        }
    }

    details = build_pvs_details(pvs, volume_stats=volume_stats)
    assert len(details) == 3

    pv1 = details[0]
    assert pv1["name"] == "pvc-111"
    assert pv1["storage_class"] == "openebs-lvm"
    assert pv1["capacity_gib"] == pytest.approx(20.0)
    assert pv1["status"] == "Bound"
    assert pv1["reclaim_policy"] == "Delete"
    assert pv1["access_modes"] == ["ReadWriteOnce"]
    assert pv1["claim_namespace"] == "proj-a"
    assert pv1["claim_name"] == "pg-data-0"
    assert pv1["node_name"] == "node-1"
    assert pv1["used_gib"] == pytest.approx(5.0)
    assert pv1["available_gib"] == pytest.approx(15.0)
    assert pv1["utilization_pct"] == pytest.approx(25.0)

    pv2 = details[1]
    assert pv2["name"] == "pvc-222"
    assert pv2["status"] == "Released"
    assert pv2["used_gib"] is None
    assert pv2["available_gib"] is None
    assert pv2["utilization_pct"] is None

    pv3 = details[2]
    assert pv3["claim_namespace"] is None
    assert pv3["claim_name"] is None
    assert pv3["node_name"] is None


def test_query_prometheus_volume_stats_parses_proxy_response():
    """query_prometheus_volume_stats queries Prometheus via K8s API proxy and maps PVC stats."""
    core_v1 = MagicMock()
    k8s_client = MagicMock()

    prom_svc = SimpleNamespace(
        metadata=SimpleNamespace(name="kube-prometheus-stack-prometheus", namespace="monitoring"),
        spec=SimpleNamespace(ports=[SimpleNamespace(name="http-web", port=9090)]),
    )
    core_v1.list_service_for_all_namespaces.return_value = SimpleNamespace(items=[prom_svc])

    def _mock_call_api(resource_path, method, **kwargs):
        assert kwargs.get("response_type") == "object"
        query = dict(kwargs.get("query_params") or []).get("query", "")
        if query == "kubelet_volume_stats_used_bytes":
            payload = {
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"namespace": "proj-a", "persistentvolumeclaim": "pg-data-0"},
                            "value": [1700000000, str(4 * 1024**3)],
                        }
                    ]
                },
            }
        elif query == "kubelet_volume_stats_capacity_bytes":
            payload = {
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"namespace": "proj-a", "persistentvolumeclaim": "pg-data-0"},
                            "value": [1700000000, str(16 * 1024**3)],
                        }
                    ]
                },
            }
        else:
            payload = {
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"namespace": "proj-a", "persistentvolumeclaim": "pg-data-0"},
                            "value": [1700000000, str(12 * 1024**3)],
                        }
                    ]
                },
            }
        return json.dumps(payload)

    k8s_client.call_api.side_effect = _mock_call_api

    stats = query_prometheus_volume_stats(core_v1, k8s_client)
    assert ("proj-a", "pg-data-0") in stats
    entry = stats[("proj-a", "pg-data-0")]
    assert entry["used_bytes"] == pytest.approx(4 * 1024**3)
    assert entry["capacity_bytes"] == pytest.approx(16 * 1024**3)
    assert entry["available_bytes"] == pytest.approx(12 * 1024**3)


def test_query_prometheus_volume_stats_handles_missing_prometheus():
    """query_prometheus_volume_stats returns empty dict if no Prometheus service or proxy error."""
    core_v1 = MagicMock()
    k8s_client = MagicMock()
    core_v1.list_service_for_all_namespaces.return_value = SimpleNamespace(items=[])

    assert query_prometheus_volume_stats(core_v1, k8s_client) == {}

    core_v1.list_service_for_all_namespaces.side_effect = RuntimeError("timeout")
    assert query_prometheus_volume_stats(core_v1, k8s_client) == {}


@pytest.mark.asyncio
async def test_poll_status_persists_pvs_details_and_state_exposes_it(
    postgresql_proc, client
):
    """poll_status saves pvs_details into K8sClusterStatus and K8sClusterState returns it."""
    settings.db_host = postgresql_proc.host
    settings.db_port = postgresql_proc.port
    settings.db_name = postgresql_proc.dbname
    settings.db_user = postgresql_proc.user
    settings.db_pass = postgresql_proc.password

    engine = create_async_engine(settings.db_async_uri)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        cluster = K8sCluster(
            name="test-pv-cluster",
            title="Test PV Cluster",
            type=K8sClusterType.IN_CLUSTER,
        )
        session.add(cluster)
        await session.commit()
        await session.refresh(cluster)

        mock_core_v1 = MagicMock()
        mock_core_v1.list_node.return_value = SimpleNamespace(items=[])
        mock_core_v1.list_pod_for_all_namespaces.return_value = SimpleNamespace(items=[])
        mock_core_v1.list_persistent_volume.return_value = SimpleNamespace(
            items=[
                _make_pv(
                    name="pv-test-1",
                    storage_class="openebs-lvm",
                    capacity="10Gi",
                    phase="Bound",
                    claim_namespace="default",
                    claim_name="my-pvc",
                    node_name="node-1",
                )
            ]
        )
        mock_core_v1.list_persistent_volume_claim_for_all_namespaces.return_value = (
            SimpleNamespace(
                items=[
                    _make_pvc(
                        name="my-pvc",
                        namespace="default",
                        storage_class="openebs-lvm",
                        volume_name="pv-test-1",
                        capacity="10Gi",
                        phase="Bound",
                    )
                ]
            )
        )
        mock_storage_v1 = MagicMock()
        mock_storage_v1.list_storage_class.return_value = SimpleNamespace(
            items=[
                SimpleNamespace(
                    metadata=SimpleNamespace(name="openebs-lvm"),
                    allow_volume_expansion=True,
                )
            ]
        )
        mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])
        mock_core_v1.list_namespaced_pod.return_value = SimpleNamespace(items=[])
        mock_core_v1.list_service_for_all_namespaces.return_value = SimpleNamespace(items=[])
        mock_core_v1.read_namespace.return_value = SimpleNamespace(
            metadata=SimpleNamespace(uid="test-cluster-uid")
        )

        mock_version_api = MagicMock()
        mock_version_api.get_code.return_value = SimpleNamespace(git_version="v1.36.3+k3s1")

        svc = K8sClusterService(None, session)
        with (
            patch("citadel.service.k8s_cluster.service.config.load_incluster_config"),
            patch("citadel.service.k8s_cluster.service.client.CoreV1Api", return_value=mock_core_v1),
            patch("citadel.service.k8s_cluster.service.client.StorageV1Api", return_value=mock_storage_v1),
            patch("citadel.service.k8s_cluster.service.client.VersionApi", return_value=mock_version_api),
            patch("citadel.service.k8s_cluster.service.client.ApiClient", return_value=MagicMock()),
        ):
            await svc.poll_status(cluster)

        state = K8sClusterState(cluster, svc)
        data = await state.get()
        assert "pvs_details" in data
        assert len(data["pvs_details"]) == 1
        assert data["pvs_details"][0]["name"] == "pv-test-1"
        assert data["pvs_details"][0]["storage_class"] == "openebs-lvm"
        assert data["pvs_details"][0]["capacity_gib"] == pytest.approx(10.0)
        assert data["pvs_details"][0]["node_name"] == "node-1"
        assert data["pvs_details"][0]["allow_volume_expansion"] is True
        assert data["pvs_details"][0]["is_attached"] is False
        assert data["pvs_details"][0]["attached_pods"] == []

        assert "pvcs_details" in data
        assert len(data["pvcs_details"]) == 1
        assert data["pvcs_details"][0]["name"] == "my-pvc"
        assert data["pvcs_details"][0]["namespace"] == "default"
        assert data["pvcs_details"][0]["volume_name"] == "pv-test-1"
        assert data["pvcs_details"][0]["allow_volume_expansion"] is True
        assert data["pvcs_details"][0]["reclaim_policy"] == "Delete"

    await engine.dispose()


def _make_pvc(
    name: str,
    namespace: str = "proj-a",
    storage_class: str = "openebs-lvm",
    volume_name: str | None = "pvc-111",
    capacity: str | None = "20Gi",
    requested: str = "20Gi",
    phase: str = "Bound",
    access_modes: list[str] | None = None,
    created_at: datetime | None = None,
):
    """Build a mock Kubernetes V1PersistentVolumeClaim object for testing."""
    return SimpleNamespace(
        metadata=SimpleNamespace(
            name=name,
            namespace=namespace,
            creation_timestamp=created_at
            or datetime(2026, 9, 1, 8, 0, 0, tzinfo=timezone.utc),
        ),
        spec=SimpleNamespace(
            storage_class_name=storage_class,
            volume_name=volume_name,
            access_modes=access_modes if access_modes is not None else ["ReadWriteOnce"],
            resources=SimpleNamespace(requests={"storage": requested}),
        ),
        status=SimpleNamespace(
            phase=phase,
            capacity={"storage": capacity} if capacity else {},
        ),
    )


def _make_pod(
    name: str,
    namespace: str = "proj-a",
    phase: str = "Running",
    pvc_names: list[str] | None = None,
    node_name: str | None = None,
):
    """Build a mock Kubernetes V1Pod object referencing optional PVCs."""
    volumes = [
        SimpleNamespace(
            persistent_volume_claim=SimpleNamespace(claim_name=pvc_name)
        )
        for pvc_name in (pvc_names or [])
    ]
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=namespace),
        spec=SimpleNamespace(volumes=volumes, node_name=node_name),
        status=SimpleNamespace(phase=phase),
    )


def test_build_pvc_node_map_excludes_terminal_and_unscheduled_pods():
    """build_pvc_node_map returns the scheduled node name for active pods mounting each PVC."""
    pods = [
        _make_pod("pod-done", namespace="ns-a", phase="Succeeded", pvc_names=["data-0"], node_name="node-old"),
        _make_pod("pod-pend", namespace="ns-a", phase="Pending", pvc_names=["data-0"], node_name=None),
        _make_pod("pod-run", namespace="ns-a", phase="Running", pvc_names=["data-0"], node_name="worker-2"),
        _make_pod("pod-fail", namespace="ns-b", phase="Failed", pvc_names=["data-1"], node_name="node-dead"),
    ]

    assert build_pvc_node_map(pods) == {("ns-a", "data-0"): "worker-2"}


def test_build_pvs_details_supports_openebs_topology_and_pod_node_fallback():
    """build_pvs_details resolves PV node_name from openebs.io/nodename or attached pod fallback."""
    pv_openebs = SimpleNamespace(
        metadata=SimpleNamespace(
            name="pv-openebs",
            creation_timestamp=datetime(2026, 9, 1, 8, 0, 0, tzinfo=timezone.utc),
        ),
        spec=SimpleNamespace(
            storage_class_name="openebs-lvm",
            capacity={"storage": "10Gi"},
            persistent_volume_reclaim_policy="Delete",
            access_modes=["ReadWriteOnce"],
            claim_ref=SimpleNamespace(namespace="ns-a", name="pvc-openebs"),
            node_affinity=SimpleNamespace(
                required=SimpleNamespace(
                    node_selector_terms=[
                        SimpleNamespace(
                            match_expressions=[
                                SimpleNamespace(
                                    key="openebs.io/nodename",
                                    operator="In",
                                    values=["storage-node-1"],
                                )
                            ]
                        )
                    ]
                )
            ),
        ),
        status=SimpleNamespace(phase="Bound"),
    )
    pv_no_affinity = _make_pv(
        name="pv-network",
        storage_class="longhorn",
        claim_namespace="ns-a",
        claim_name="pvc-net",
        node_name=None,
    )

    details = build_pvs_details(
        [pv_openebs, pv_no_affinity],
        pvc_nodes={("ns-a", "pvc-net"): "worker-3"},
    )
    assert details[0]["node_name"] == "storage-node-1"
    assert details[1]["node_name"] == "worker-3"


def test_build_pvc_pod_map_excludes_terminal_pods():
    """build_pvc_pod_map includes active pods and excludes Succeeded/Failed pods."""
    pods = [
        _make_pod("pod-run", namespace="ns-a", phase="Running", pvc_names=["data-0"]),
        _make_pod("pod-pend", namespace="ns-a", phase="Pending", pvc_names=["data-0"]),
        _make_pod("pod-done", namespace="ns-a", phase="Succeeded", pvc_names=["data-0"]),
        _make_pod("pod-fail", namespace="ns-a", phase="Failed", pvc_names=["data-0"]),
        _make_pod("pod-other", namespace="ns-b", phase="Running", pvc_names=["data-0"]),
    ]

    mapping = build_pvc_pod_map(pods)
    assert mapping == {
        ("ns-a", "data-0"): ["pod-pend", "pod-run"],
        ("ns-b", "data-0"): ["pod-other"],
    }


def test_build_pvs_details_includes_attachment_and_expansion_flags():
    """build_pvs_details attaches pod references and StorageClass allowVolumeExpansion."""
    pvs = [
        _make_pv(
            name="pv-1",
            storage_class="expandable-sc",
            claim_namespace="ns-a",
            claim_name="pvc-1",
        ),
        _make_pv(
            name="pv-2",
            storage_class="fixed-sc",
            phase="Released",
            reclaim_policy="Retain",
            claim_namespace="ns-a",
            claim_name="pvc-2",
        ),
    ]
    pvc_pods = {("ns-a", "pvc-1"): ["app-pod-0"]}
    storage_classes = {"expandable-sc": True, "fixed-sc": False}

    details = build_pvs_details(pvs, pvc_pods=pvc_pods, storage_classes=storage_classes)
    assert details[0]["is_attached"] is True
    assert details[0]["attached_pods"] == ["app-pod-0"]
    assert details[0]["allow_volume_expansion"] is True

    assert details[1]["is_attached"] is False
    assert details[1]["attached_pods"] == []
    assert details[1]["allow_volume_expansion"] is False


def test_build_pvcs_details_merges_pv_reclaim_policy_pods_and_stats():
    """build_pvcs_details normalizes PVCs and merges PV reclaim policy, pods, SC, and stats."""
    pvs = [
        _make_pv(
            name="pv-retain",
            storage_class="expandable-sc",
            capacity="30Gi",
            reclaim_policy="Retain",
            claim_namespace="ns-a",
            claim_name="pvc-a",
        ),
    ]
    pvcs = [
        _make_pvc(
            name="pvc-a",
            namespace="ns-a",
            storage_class="expandable-sc",
            volume_name="pv-retain",
            capacity="30Gi",
            requested="30Gi",
            phase="Bound",
        ),
        _make_pvc(
            name="pvc-b",
            namespace="ns-b",
            storage_class="fixed-sc",
            volume_name=None,
            capacity=None,
            requested="5Gi",
            phase="Pending",
        ),
    ]
    volume_stats = {
        ("ns-a", "pvc-a"): {
            "used_bytes": 6 * 1024**3,
            "capacity_bytes": 30 * 1024**3,
            "available_bytes": 24 * 1024**3,
        }
    }
    pvc_pods = {("ns-a", "pvc-a"): ["worker-0"]}
    storage_classes = {"expandable-sc": True, "fixed-sc": False}

    details = build_pvcs_details(
        pvcs,
        pvs_items=pvs,
        volume_stats=volume_stats,
        pvc_pods=pvc_pods,
        storage_classes=storage_classes,
    )
    assert len(details) == 2

    a = details[0]
    assert a["name"] == "pvc-a"
    assert a["namespace"] == "ns-a"
    assert a["reclaim_policy"] == "Retain"
    assert a["allow_volume_expansion"] is True
    assert a["is_attached"] is True
    assert a["attached_pods"] == ["worker-0"]
    assert a["used_gib"] == pytest.approx(6.0)
    assert a["utilization_pct"] == pytest.approx(20.0)

    b = details[1]
    assert b["name"] == "pvc-b"
    assert b["capacity_gib"] == pytest.approx(5.0)
    assert b["reclaim_policy"] is None
    assert b["allow_volume_expansion"] is False
    assert b["is_attached"] is False


def test_format_k8s_storage_quantity():
    """format_k8s_storage_quantity formats whole GiB as Gi and fractional as Mi."""
    assert format_k8s_storage_quantity(20.0) == "20Gi"
    assert format_k8s_storage_quantity(10.5) == "10752Mi"


@pytest.mark.asyncio
async def test_delete_volume_unbound_pv_succeeds():
    """delete_volume deletes a Released/Available unattached PV."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-released",
        phase="Released",
        reclaim_policy="Retain",
        claim_namespace=None,
        claim_name=None,
    )

    with patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1):
        res = await svc.delete_volume(cluster, "pv-released")

    core_v1.delete_persistent_volume.assert_called_once_with(name="pv-released")
    assert res["deleted_pv"] == "pv-released"
    assert res["reclaim_policy"] == "Retain"


@pytest.mark.asyncio
async def test_delete_volume_rejects_bound_pv():
    """delete_volume refuses to delete a Bound PV and raises VolumeInUseError."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-bound",
        phase="Bound",
        claim_namespace="proj-a",
        claim_name="pvc-a",
    )

    with patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1):
        with pytest.raises(VolumeInUseError, match="Bound"):
            await svc.delete_volume(cluster, "pv-bound")

    core_v1.delete_persistent_volume.assert_not_called()


@pytest.mark.asyncio
async def test_delete_volume_attached_to_pod_raises_conflict():
    """delete_volume rejects non-Bound PV if an active pod still references its claim."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-attached",
        phase="Released",
        claim_namespace="proj-a",
        claim_name="pvc-a",
    )
    core_v1.list_namespaced_pod.return_value = SimpleNamespace(
        items=[_make_pod("db-0", namespace="proj-a", phase="Running", pvc_names=["pvc-a"])]
    )

    with patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1):
        with pytest.raises(VolumeInUseError, match="db-0"):
            await svc.delete_volume(cluster, "pv-attached")

    core_v1.delete_persistent_volume.assert_not_called()


@pytest.mark.asyncio
async def test_delete_pvc_unattached_succeeds():
    """delete_pvc deletes an unattached PVC and reports reclaim policy."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-unused",
        namespace="proj-a",
        volume_name="pv-unused",
    )
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-unused",
        reclaim_policy="Retain",
    )
    core_v1.list_namespaced_pod.return_value = SimpleNamespace(
        items=[_make_pod("job-done", namespace="proj-a", phase="Succeeded", pvc_names=["pvc-unused"])]
    )

    with patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1):
        res = await svc.delete_pvc(cluster, "proj-a", "pvc-unused")

    core_v1.delete_namespaced_persistent_volume_claim.assert_called_once_with(
        name="pvc-unused",
        namespace="proj-a",
    )
    assert res["deleted_pvc"] == "proj-a/pvc-unused"
    assert res["reclaim_policy"] == "Retain"


@pytest.mark.asyncio
async def test_delete_pvc_attached_to_pod_raises_conflict():
    """delete_pvc rejects deletion when an active pod mounts the PVC."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-busy",
        namespace="proj-a",
    )
    core_v1.list_namespaced_pod.return_value = SimpleNamespace(
        items=[_make_pod("web-1", namespace="proj-a", phase="Running", pvc_names=["pvc-busy"])]
    )

    with patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1):
        with pytest.raises(VolumeInUseError, match="web-1"):
            await svc.delete_pvc(cluster, "proj-a", "pvc-busy")

    core_v1.delete_namespaced_persistent_volume_claim.assert_not_called()


@pytest.mark.asyncio
async def test_resize_volume_increases_pvc_storage():
    """resize_volume patches the bound PVC when StorageClass allows expansion."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    storage_v1 = MagicMock()
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-1",
        phase="Bound",
        claim_namespace="proj-a",
        claim_name="pvc-1",
    )
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-1",
        namespace="proj-a",
        storage_class="expand-sc",
        capacity="20Gi",
        requested="20Gi",
        phase="Bound",
    )
    storage_v1.read_storage_class.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="expand-sc"),
        allow_volume_expansion=True,
    )

    with (
        patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1),
        patch.object(K8sClusterService, "_get_storage_v1_client", return_value=storage_v1),
    ):
        res = await svc.resize_volume(cluster, "pv-1", 30.0)

    core_v1.patch_namespaced_persistent_volume_claim.assert_called_once_with(
        name="pvc-1",
        namespace="proj-a",
        body={"spec": {"resources": {"requests": {"storage": "30Gi"}}}},
    )
    assert res["previous_size_gib"] == pytest.approx(20.0)
    assert res["requested_size_gib"] == pytest.approx(30.0)
    assert res["requested_quantity"] == "30Gi"


@pytest.mark.asyncio
async def test_resize_pvc_increases_storage():
    """resize_pvc patches PVC directly when StorageClass allows expansion."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    storage_v1 = MagicMock()
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-1",
        namespace="proj-a",
        storage_class="expand-sc",
        capacity="10Gi",
        requested="10Gi",
        phase="Bound",
    )
    storage_v1.read_storage_class.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="expand-sc"),
        allow_volume_expansion=True,
    )

    with (
        patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1),
        patch.object(K8sClusterService, "_get_storage_v1_client", return_value=storage_v1),
    ):
        res = await svc.resize_pvc(cluster, "proj-a", "pvc-1", 15.0)

    core_v1.patch_namespaced_persistent_volume_claim.assert_called_once_with(
        name="pvc-1",
        namespace="proj-a",
        body={"spec": {"resources": {"requests": {"storage": "15Gi"}}}},
    )
    assert res["requested_quantity"] == "15Gi"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_size", [20.0, 10.0])
async def test_resize_rejects_shrink_or_equal_size(bad_size):
    """resize_pvc rejects requested sizes less than or equal to current capacity."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    storage_v1 = MagicMock()
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-1",
        namespace="proj-a",
        storage_class="expand-sc",
        capacity="20Gi",
        requested="20Gi",
        phase="Bound",
    )
    storage_v1.read_storage_class.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="expand-sc"),
        allow_volume_expansion=True,
    )

    with (
        patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1),
        patch.object(K8sClusterService, "_get_storage_v1_client", return_value=storage_v1),
    ):
        with pytest.raises(ValueError, match="greater than"):
            await svc.resize_pvc(cluster, "proj-a", "pvc-1", bad_size)

    core_v1.patch_namespaced_persistent_volume_claim.assert_not_called()


@pytest.mark.asyncio
async def test_resize_rejects_non_expandable_storage_class():
    """resize_pvc rejects expansion when StorageClass allow_volume_expansion is False."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    storage_v1 = MagicMock()
    core_v1.read_namespaced_persistent_volume_claim.return_value = _make_pvc(
        name="pvc-1",
        namespace="proj-a",
        storage_class="fixed-sc",
        capacity="20Gi",
        requested="20Gi",
        phase="Bound",
    )
    storage_v1.read_storage_class.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="fixed-sc"),
        allow_volume_expansion=False,
    )

    with (
        patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1),
        patch.object(K8sClusterService, "_get_storage_v1_client", return_value=storage_v1),
    ):
        with pytest.raises(ValueError, match="does not allow volume expansion"):
            await svc.resize_pvc(cluster, "proj-a", "pvc-1", 40.0)

    core_v1.patch_namespaced_persistent_volume_claim.assert_not_called()


@pytest.mark.asyncio
async def test_resize_rejects_unbound_pv():
    """resize_volume rejects PVs that are not Bound to a PVC."""
    svc = K8sClusterService(None, MagicMock())
    cluster = K8sCluster(name="c1", title="C1", type=K8sClusterType.IN_CLUSTER)
    core_v1 = MagicMock()
    storage_v1 = MagicMock()
    core_v1.read_persistent_volume.return_value = _make_pv(
        name="pv-available",
        phase="Available",
        claim_namespace=None,
        claim_name=None,
    )

    with (
        patch.object(K8sClusterService, "_get_core_v1_client", return_value=core_v1),
        patch.object(K8sClusterService, "_get_storage_v1_client", return_value=storage_v1),
    ):
        with pytest.raises(ValueError, match="Bound"):
            await svc.resize_volume(cluster, "pv-available", 40.0)

    core_v1.patch_namespaced_persistent_volume_claim.assert_not_called()
