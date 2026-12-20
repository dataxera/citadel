# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Request
import pytest
from sqlmodel import Session

from citadel.platform_service.overview import (
    ServiceOverviewSpec,
    _extract_pod_info,
    collect_platform_overview,
)
from citadel.platform_service.pgsql import PgSqlPlatform, PgSqlPlatformService, PgSqlPlatformState
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.project.probe_client import ProbeClientError


def _make_pod(
    name: str,
    phase: str = "Running",
    ready: bool = True,
    restarts: int = 0,
    deletion_timestamp: datetime | None = None,
    namespace: str = "proj-ns",
    pvc_names: list[str] | None = None,
):
    """Build a mock Kubernetes Pod object."""
    volumes = [
        SimpleNamespace(persistent_volume_claim=SimpleNamespace(claim_name=claim))
        for claim in (pvc_names or [])
    ]
    return SimpleNamespace(
        metadata=SimpleNamespace(
            name=name,
            namespace=namespace,
            creation_timestamp=datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc),
            deletion_timestamp=deletion_timestamp,
        ),
        spec=SimpleNamespace(
            node_name="worker-1",
            volumes=volumes,
            containers=[
                SimpleNamespace(
                    resources=SimpleNamespace(
                        requests={"cpu": "500m", "memory": "1Gi"},
                        limits={"cpu": "1", "memory": "2Gi"},
                    )
                )
            ],
        ),
        status=SimpleNamespace(
            phase=phase,
            pod_ip="10.42.0.15",
            container_statuses=[
                SimpleNamespace(
                    ready=ready,
                    restart_count=restarts,
                    state=SimpleNamespace(waiting=None, terminated=None),
                )
            ],
        ),
    )


def _make_service(name: str, svc_type: str = "ClusterIP", port: int = 5432):
    """Build a mock Kubernetes Service object."""
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        spec=SimpleNamespace(
            type=svc_type,
            cluster_ip="10.43.0.10",
            external_i_ps=[],
            ports=[
                SimpleNamespace(
                    name="pg",
                    port=port,
                    target_port=port,
                    protocol="TCP",
                )
            ],
        ),
        status=SimpleNamespace(load_balancer=SimpleNamespace(ingress=[])),
    )


def _make_pvc(
    name: str,
    capacity: str = "10Gi",
    namespace: str = "proj-ns",
    storage_class: str = "local-path",
    volume_name: str = "pv-pg1-1",
):
    """Build a mock Kubernetes PersistentVolumeClaim object."""
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=namespace),
        spec=SimpleNamespace(
            storage_class_name=storage_class,
            volume_name=volume_name,
            access_modes=["ReadWriteOnce"],
            resources=SimpleNamespace(requests={"storage": capacity}),
        ),
        status=SimpleNamespace(
            phase="Bound",
            capacity={"storage": capacity},
        ),
    )


@pytest.mark.asyncio
async def test_pgsql_overview_spec():
    """Verify PgSqlPlatformService.overview_spec returns CNPG and PgBouncer selectors."""
    svc = PgSqlPlatformService(MagicMock(spec=Request), MagicMock(spec=Session))
    model = PgSqlPlatform(name="pg-prod", project_id=1, enable_loadbalancer=False)
    spec = await svc.overview_spec(model)
    assert "cnpg.io/cluster=pg-prod" in spec.pod_label_selectors
    assert "cnpg.io/poolerName=pg-prod-pooler-rw" in spec.pod_label_selectors
    assert "pg-prod-rw" in spec.service_names
    assert "pg-prod-pooler-rw" in spec.service_names
    assert "pg-prod-pgbouncer-lb" not in spec.service_names

    model_lb = PgSqlPlatform(name="pg-prod", project_id=1, enable_loadbalancer=True)
    spec_lb = await svc.overview_spec(model_lb)
    assert "pg-prod-pgbouncer-lb" in spec_lb.service_names


@pytest.mark.asyncio
async def test_get_overview_inactive_returns_empty():
    """Verify get_overview returns inactive empty payload when service is decommissioned."""
    svc = PgSqlPlatformService(MagicMock(spec=Request), MagicMock(spec=Session))
    model = PgSqlPlatform(id=1, name="pg-idle", project_id=1)
    svc.platform_state = AsyncMock(
        return_value=PgSqlPlatformState(platform_id=1, active=False, status="offline")
    )

    result = await svc.get_overview(model)
    assert result["active"] is False
    assert result["pods"] == []
    assert result["services"] == []
    assert result["alerts"] == []


@pytest.mark.asyncio
async def test_collect_platform_overview_with_probe_prometheus_and_alertmanager():
    """Verify collect_platform_overview gathers pods, probe status, Prometheus metrics, and Alertmanager alerts."""
    cluster = K8sCluster(
        id=99, name="c1", title="C1", type=K8sClusterType.IN_CLUSTER
    )
    spec = ServiceOverviewSpec(
        pod_label_selectors=["cnpg.io/cluster=pg1"],
        service_names=["pg1-rw"],
        pvc_label_selectors=["cnpg.io/cluster=pg1"],
        discover_from_argocd=True,
        alert_match_names=["pg1"],
    )

    mock_api_client = MagicMock()
    mock_core_v1 = MagicMock()
    mock_custom_api = MagicMock()

    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "resources": [
                {"kind": "Service", "name": "pg1-ro", "namespace": "proj-ns"},
                {"kind": "PersistentVolumeClaim", "name": "pg1-1", "namespace": "proj-ns"},
            ]
        }
    }
    mock_core_v1.list_namespaced_pod.return_value = SimpleNamespace(
        items=[_make_pod("pg1-1", phase="Running", ready=True, restarts=1, pvc_names=["pg1-1"])]
    )
    mock_core_v1.read_namespaced_service.side_effect = lambda name, namespace: _make_service(name)
    mock_core_v1.list_namespaced_persistent_volume_claim.return_value = SimpleNamespace(
        items=[_make_pvc("pg1-1", "10Gi")]
    )
    mock_core_v1.read_persistent_volume.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="pv-pg1-1", creation_timestamp=None),
        spec=SimpleNamespace(
            persistent_volume_reclaim_policy="Retain",
            storage_class_name="local-path",
            access_modes=["ReadWriteOnce"],
            capacity={"storage": "10Gi"},
            claim_ref=SimpleNamespace(namespace="proj-ns", name="pg1-1"),
        ),
        status=SimpleNamespace(phase="Bound"),
    )
    mock_storage_v1 = MagicMock()
    mock_storage_v1.list_storage_class.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(
                metadata=SimpleNamespace(name="local-path"),
                allow_volume_expansion=True,
            )
        ]
    )

    # Alertmanager + Prometheus service discovery
    def _list_svcs(label_selector=""):
        if "alertmanager" in label_selector:
            return SimpleNamespace(
                items=[
                    SimpleNamespace(
                        metadata=SimpleNamespace(namespace="monitoring", name="am-svc"),
                        spec=SimpleNamespace(
                            ports=[SimpleNamespace(name="http-web", port=9093)]
                        ),
                    )
                ]
            )
        if "prometheus" in label_selector:
            return SimpleNamespace(
                items=[
                    SimpleNamespace(
                        metadata=SimpleNamespace(namespace="monitoring", name="prom-svc"),
                        spec=SimpleNamespace(
                            ports=[SimpleNamespace(name="http-web", port=9090)]
                        ),
                    )
                ]
            )
        return SimpleNamespace(items=[])

    mock_core_v1.list_service_for_all_namespaces.side_effect = _list_svcs

    def _call_api(path, method, query_params=None, **_kwargs):
        if "am-svc" in path:
            return json.dumps(
                [
                    {
                        "labels": {
                            "alertname": "PostgreSQLHighConnections",
                            "severity": "warning",
                            "namespace": "proj-ns",
                            "pod": "pg1-1",
                        },
                        "annotations": {"summary": "Connections above 80%"},
                        "status": {"state": "active"},
                        "startsAt": "2026-12-05T10:00:00Z",
                    },
                    {
                        "labels": {
                            "alertname": "OtherNamespaceAlert",
                            "severity": "critical",
                            "namespace": "other-ns",
                            "pod": "pg1-1",
                        },
                        "annotations": {"summary": "Should be filtered out"},
                        "status": {"state": "active"},
                    },
                ]
            )
        q = dict(query_params or []).get("query", "")
        if "container_cpu_usage_seconds_total" in q:
            return json.dumps(
                {
                    "data": {
                        "result": [
                            {"metric": {"pod": "pg1-1"}, "value": [1700000000, "0.25"]}
                        ]
                    }
                }
            )
        if "container_memory_working_set_bytes" in q:
            return json.dumps(
                {
                    "data": {
                        "result": [
                            {
                                "metric": {"pod": "pg1-1"},
                                "value": [1700000000, str(512 * 1024 * 1024)],
                            }
                        ]
                    }
                }
            )
        if "kubelet_volume_stats_used_bytes" in q:
            return json.dumps(
                {
                    "data": {
                        "result": [
                            {
                                "metric": {"persistentvolumeclaim": "pg1-1"},
                                "value": [1700000000, str(2 * 1024**3)],
                            }
                        ]
                    }
                }
            )
        return json.dumps({"data": {"result": []}})

    mock_api_client.call_api.side_effect = _call_api

    async def _mock_probe_tcp(_cluster, _ns, payload):
        if payload["host"].startswith("pg1-rw."):
            return {"status": "ok", "latency_ms": 4, "message": "TCP connection succeeded"}
        raise ProbeClientError("probe unreachable")

    with (
        patch("citadel.platform_service.overview._build_k8s_client", return_value=mock_api_client),
        patch("citadel.platform_service.overview.client.CoreV1Api", return_value=mock_core_v1),
        patch("citadel.platform_service.overview.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.overview.client.StorageV1Api", return_value=mock_storage_v1),
        patch("citadel.platform_service.overview.probe_tcp", side_effect=_mock_probe_tcp),
    ):
        result = await collect_platform_overview(
            cluster=cluster,
            namespace="proj-ns",
            service_name="pg1",
            spec=spec,
            refresh=True,
        )

    assert result["active"] is True
    assert len(result["pods"]) == 1
    assert result["pods"][0]["name"] == "pg1-1"
    assert result["pods"][0]["cpu_used_cores"] == 0.25
    assert result["pods"][0]["memory_used_gib"] == 0.5

    svc_map = {s["name"]: s for s in result["services"]}
    assert svc_map["pg1-rw"]["ports"][0]["probe"]["status"] == "online"
    assert svc_map["pg1-rw"]["ports"][0]["probe"]["latency_ms"] == 4
    assert svc_map["pg1-ro"]["ports"][0]["probe"]["status"] == "unknown"

    assert result["resources"]["cpu"]["used_cores"] == 0.25
    assert result["resources"]["cpu"]["requested_cores"] == 0.5
    assert result["resources"]["memory"]["used_gib"] == 0.5
    assert result["resources"]["storage"]["used_gib"] == 2.0
    assert result["resources"]["storage"]["capacity_gib"] == 10.0
    assert len(result["resources"]["storage"]["pvcs"]) == 1
    pvc_detail = result["resources"]["storage"]["pvcs"][0]
    assert pvc_detail["name"] == "pg1-1"
    assert pvc_detail["namespace"] == "proj-ns"
    assert pvc_detail["status"] == "Bound"
    assert pvc_detail["phase"] == "Bound"
    assert pvc_detail["storage_class"] == "local-path"
    assert pvc_detail["volume_name"] == "pv-pg1-1"
    assert pvc_detail["reclaim_policy"] == "Retain"
    assert pvc_detail["attached_pods"] == ["pg1-1"]
    assert pvc_detail["is_attached"] is True
    assert pvc_detail["allow_volume_expansion"] is True
    assert pvc_detail["used_gib"] == 2.0
    assert pvc_detail["capacity_gib"] == 10.0
    assert pvc_detail["utilization_pct"] == 20.0
    assert result["resources"]["storage"]["cluster_id"] == 99
    assert len(result["resources"]["storage"]["pvs"]) == 1
    pv_detail = result["resources"]["storage"]["pvs"][0]
    assert pv_detail["name"] == "pv-pg1-1"
    assert pv_detail["status"] == "Bound"
    assert pv_detail["reclaim_policy"] == "Retain"
    assert pv_detail["storage_class"] == "local-path"
    assert pv_detail["claim_namespace"] == "proj-ns"
    assert pv_detail["claim_name"] == "pg1-1"
    assert pv_detail["allow_volume_expansion"] is True
    assert pv_detail["used_gib"] == 2.0
    assert pv_detail["capacity_gib"] == 10.0
    assert pv_detail["utilization_pct"] == 20.0

    assert result["alertmanager_available"] is True
    assert result["prometheus_available"] is True
    assert len(result["alerts"]) == 1
    assert result["alerts"][0]["name"] == "PostgreSQLHighConnections"
    assert result["alerts"][0]["source"] == "alertmanager"


def test_extract_pod_info_terminating_when_deletion_timestamp_set():
    """Verify _extract_pod_info reports Terminating when pod metadata.deletion_timestamp is set."""
    pod = _make_pod(
        "pg1-terminating",
        phase="Running",
        ready=False,
        deletion_timestamp=datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc),
    )
    info = _extract_pod_info(pod)
    assert info["phase"] == "Terminating"
    assert info["status_reason"] == "Terminating"


def test_extract_pod_info_running_when_no_deletion_timestamp():
    """Verify _extract_pod_info reports Running when pod metadata.deletion_timestamp is None."""
    pod = _make_pod("pg1-running", phase="Running", ready=True, deletion_timestamp=None)
    info = _extract_pod_info(pod)
    assert info["phase"] == "Running"
    assert info["status_reason"] == "Running"


def test_pgsql_overview_route_registered():
    """Verify GET /platform/pgsql/{id}/_overview route is registered on the router."""
    router = PgSqlPlatformService.router()
    paths = [route.path for route in router.routes]
    assert "/platform/pgsql/{id}/_overview" in paths


@pytest.mark.asyncio
async def test_all_platform_services_overview_specs_and_routes():
    """Verify every platform service defines valid overview_spec selectors and registers _overview."""
    from citadel.platform_service.airflow import AirflowPlatform, AirflowPlatformService
    from citadel.platform_service.custom_app import CustomAppPlatform, CustomAppPlatformService
    from citadel.platform_service.doris import DorisPlatform, DorisPlatformService
    from citadel.platform_service.hive_metastore import (
        HiveMetastorePlatform,
        HiveMetastorePlatformService,
    )
    from citadel.platform_service.kafka import KafkaPlatform, KafkaPlatformService
    from citadel.platform_service.nifi import NifiPlatform, NifiPlatformService
    from citadel.platform_service.superset import SupersetPlatform, SupersetPlatformService
    from citadel.platform_service.trino import TrinoPlatform, TrinoPlatformService

    cases = [
        (AirflowPlatformService, AirflowPlatform(name="af-1", project_id=1), "release=af-1", "/platform/airflow/{id}/_overview"),
        (CustomAppPlatformService, CustomAppPlatform(name="ca-1", project_id=1, image="nginx:1.27"), "app.kubernetes.io/instance=ca-1", "/platform/custom-app/{id}/_overview"),
        (DorisPlatformService, DorisPlatform(name="doris-1", project_id=1), "app.doris.cluster=doris-1", "/platform/doris/{id}/_overview"),
        (HiveMetastorePlatformService, HiveMetastorePlatform(name="hms-1", project_id=1), "app.kubernetes.io/instance=hms-1", "/platform/hive-metastore/{id}/_overview"),
        (KafkaPlatformService, KafkaPlatform(name="kafka-1", project_id=1), "strimzi.io/cluster=kafka-1", "/platform/kafka/{id}/_overview"),
        (NifiPlatformService, NifiPlatform(name="nifi-1", project_id=1), "nifi_cr=nifi-1", "/platform/nifi/{id}/_overview"),
        (SupersetPlatformService, SupersetPlatform(name="sup-1", project_id=1), "app.kubernetes.io/instance=sup-1", "/platform/superset/{id}/_overview"),
        (TrinoPlatformService, TrinoPlatform(name="trino-1", project_id=1), "app.kubernetes.io/instance=trino-1", "/platform/trino/{id}/_overview"),
    ]

    req = MagicMock(spec=Request)
    sess = MagicMock(spec=Session)
    for svc_cls, model, expected_pod_selector, expected_route in cases:
        svc = svc_cls(req, sess)
        spec = await svc.overview_spec(model)
        assert expected_pod_selector in spec.pod_label_selectors
        assert spec.discover_from_argocd is True
        paths = [route.path for route in svc_cls.router().routes]
        assert expected_route in paths
