# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

from citadel.config import settings
from citadel.service.k8s_cluster.model import K8sClusterStatus
from citadel.service.project.model import Project
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.trino.model import TrinoPlatform, TrinoPlatformState


def _get_sync_engine():
    """Return a synchronous SQLAlchemy engine for test DB setup."""
    return create_engine(settings.db_uri)


def test_fleet_overview_empty(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Empty fleet returns healthy summary with feature-flagged platforms hidden by default."""
    resp = client.get("/api/v1/fleet/_overview")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    assert data["summary"]["health"] == "healthy"
    assert data["summary"]["clusters_online"] == 0
    assert data["summary"]["clusters_total"] == 0
    assert data["summary"]["nodes_ready"] == 0
    assert data["summary"]["nodes_total"] == 0
    assert data["summary"]["actions_required_count"] == 0
    assert data["actions_required"] == []
    assert data["clusters"] == []
    assert data["alerts"] == []
    assert len(data["platforms"]) == 9
    platform_keys = {p["key"] for p in data["platforms"]}
    assert "foundationdb" not in platform_keys
    assert "doris_disaggregated" not in platform_keys

    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    resp_enabled = client.get("/api/v1/fleet/_overview")
    assert resp_enabled.status_code == 200, resp_enabled.text
    assert len(resp_enabled.json()["data"]["platforms"]) == 11


def test_fleet_overview_healthy_fleet(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Healthy cluster, synced integrations, and online platform service produce healthy overview."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        status = K8sClusterStatus(
            k8s_cluster_id=test_cluster["id"],
            status="online",
            k8s_version="v1.31.2",
            node_count=2,
            nodes_status={"node-1": "Ready", "node-2": "Ready"},
            nodes_details=[
                {"name": "node-1", "status": "Ready", "conditions": []},
                {"name": "node-2", "status": "Ready", "conditions": []},
            ],
            cpu_total=16.0,
            cpu_allocated=4.5,
            ram_total=64.0,
            ram_allocated=20.0,
            pvs_details=[
                {"name": "pv-1", "capacity_gib": 100.0, "used_gib": 32.5, "status": "Bound"},
                {"name": "pv-2", "capacity_gib": 50.0, "used_gib": None, "status": "Available"},
            ],
            argocd_installed=True,
            cert_manager_installed=True,
            cnpg_installed=True,
            envoy_gateway_installed=True,
            kafka_operator_installed=True,
            nifikop_installed=True,
            doris_operator_installed=True,
            fdb_operator_installed=True,
            kube_prometheus_stack_installed=True,
            integrations_status={
                "argocd": {"status": "online"},
                "cert_manager": {"status": "online"},
                "cnpg": {"status": "online"},
                "envoy_gateway": {"status": "online"},
                "kafka_operator": {"status": "online"},
                "nifikop": {"status": "online"},
                "doris_operator": {"status": "online"},
                "fdb_operator": {"status": "online"},
                "kube_prometheus_stack": {"status": "online"},
            },
            sync_state={"status": "completed"},
        )
        session.add(status)

        proj = session.exec(
            select(Project).where(Project.id == test_project["id"])
        ).one()
        proj.sync_state = {"status": "completed"}
        session.add(proj)

        pg = PgSqlPlatform(
            name="pg-main",
            title="Primary PG",
            project_id=test_project["id"],
        )
        session.add(pg)
        session.flush()
        session.add(
            PgSqlPlatformState(
                platform_id=pg.id,
                status="online",
                active=True,
            )
        )
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], True),
    ):
        resp = client.get("/api/v1/fleet/_overview")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    assert data["summary"]["health"] == "healthy"
    assert data["summary"]["clusters_online"] == 1
    assert data["summary"]["clusters_total"] == 1
    assert data["summary"]["nodes_ready"] == 2
    assert data["summary"]["nodes_total"] == 2
    assert data["summary"]["cpu_total"] == 16.0
    assert data["summary"]["cpu_allocated"] == 4.5
    assert data["summary"]["ram_total"] == 64.0
    assert data["summary"]["ram_allocated"] == 20.0
    assert data["summary"]["services_online"] == 1
    assert data["summary"]["services_total"] == 1

    cluster_card = data["clusters"][0]
    assert cluster_card["pv_count"] == 2
    assert cluster_card["pv_bound"] == 1
    assert cluster_card["storage_total_gib"] == 150.0
    assert cluster_card["storage_used_gib"] == 32.5
    assert cluster_card["integrations_installed"] == 8
    assert cluster_card["integrations_total"] == 8
    assert cluster_card["projects_count"] == 1
    assert cluster_card["services_total"] == 1
    assert cluster_card["services_online"] == 1
    assert cluster_card["services_degraded"] == 0
    assert cluster_card["alerts_total"] == 0
    assert cluster_card["alerts_critical"] == 0
    assert cluster_card["alerts_warning"] == 0
    assert data["actions_required"] == []

    cluster_entry = data["clusters"][0]
    assert cluster_entry["status"] == "online"
    assert cluster_entry["needs_sync"] is False
    assert cluster_entry["ready_nodes"] == 2

    pg_summary = next(p for p in data["platforms"] if p["key"] == "pgsql")
    assert pg_summary["online"] == 1
    assert pg_summary["total"] == 1


def test_fleet_overview_degraded_and_actions_required(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Degraded cluster, NotReady node, sync errors, and failing services populate actions_required."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        # Cluster 1: online but NotReady node + missing integration + sync error
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                k8s_version="v1.31.2",
                node_count=2,
                nodes_details=[
                    {"name": "node-1", "status": "Ready", "conditions": []},
                    {
                        "name": "node-2",
                        "status": "NotReady",
                        "conditions": [{"type": "MemoryPressure", "status": "True"}],
                    },
                ],
                cpu_total=8.0,
                cpu_allocated=6.0,
                ram_total=32.0,
                ram_allocated=24.0,
                argocd_installed=True,
                cert_manager_installed=False,
                sync_state={"status": "completed_with_errors"},
            )
        )

        # Project with sync error
        proj = session.exec(
            select(Project).where(Project.id == test_project["id"])
        ).one()
        proj.sync_state = {"status": "error", "error": "Failed to sync issuer"}
        session.add(proj)

        # Error PgSql + Pending Trino
        pg = PgSqlPlatform(
            name="pg-broken",
            title="Broken PG",
            project_id=test_project["id"],
        )
        session.add(pg)
        session.flush()
        session.add(
            PgSqlPlatformState(
                platform_id=pg.id,
                status="error",
                active=True,
                message="CrashLoopBackOff on primary pod",
            )
        )

        trino = TrinoPlatform(
            name="trino-slow",
            title="Pending Trino",
            project_id=test_project["id"],
        )
        session.add(trino)
        session.flush()
        session.add(
            TrinoPlatformState(
                platform_id=trino.id,
                status="pending",
                active=True,
                message="Waiting for coordinator",
            )
        )
        session.commit()

    # Create a second cluster that is offline
    c2_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "dr-cluster",
            "title": "DR Cluster",
            "type": "remote",
            "kubeconfig": "dummy",
        },
    )
    assert c2_resp.status_code == 200
    c2_id = c2_resp.json()["data"]["id"]

    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=c2_id,
                status="offline",
                message="Connection refused",
                node_count=3,
            )
        )
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], False),
    ):
        resp = client.get("/api/v1/fleet/_overview")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    assert data["summary"]["health"] == "critical"
    assert data["summary"]["clusters_online"] == 1
    assert data["summary"]["clusters_total"] == 2
    assert data["summary"]["nodes_ready"] == 1
    assert data["summary"]["nodes_total"] == 5
    assert data["summary"]["services_error"] == 1
    assert data["summary"]["services_pending"] == 1

    categories = {a["category"] for a in data["actions_required"]}
    assert "cluster" in categories
    assert "node" in categories
    assert "integration_sync" in categories
    assert "platform_service" in categories

    # Critical actions must be sorted before warnings
    severities = [a["severity"] for a in data["actions_required"]]
    first_warning_idx = severities.index("warning") if "warning" in severities else len(severities)
    assert all(s == "critical" for s in severities[:first_warning_idx])


def test_fleet_overview_alerts_aggregation(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Active alerts from Alertmanager are aggregated and critical alerts create actions."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                kube_prometheus_stack_installed=True,
            )
        )
        session.commit()

    mock_alerts = [
        {
            "name": "KubePodCrashLooping",
            "severity": "critical",
            "state": "active",
            "summary": "Pod pg-main-1 is crash looping",
            "description": "CrashLoopBackOff",
            "starts_at": "2026-12-05T06:00:00Z",
            "namespace": "test-project",
            "labels": {"alertname": "KubePodCrashLooping", "severity": "critical", "namespace": "test-project"},
            "source": "alertmanager",
        },
        {
            "name": "HighMemoryUsage",
            "severity": "warning",
            "state": "active",
            "summary": "Node memory above 85%",
            "description": "",
            "starts_at": "2026-12-05T06:10:00Z",
            "namespace": "monitoring",
            "labels": {"alertname": "HighMemoryUsage", "severity": "warning", "namespace": "monitoring"},
            "source": "alertmanager",
        },
    ]

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=(mock_alerts, True),
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["summary"]["alerts_critical"] == 1
    assert data["summary"]["alerts_warning"] == 1
    assert len(data["alerts"]) == 2
    assert any(
        a["category"] == "alert" and a["severity"] == "critical"
        for a in data["actions_required"]
    )


def test_fleet_overview_project_scoping(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Passing project_id scopes platforms, actions, and alerts to that project."""
    p2_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "other-project",
            "title": "Other Project",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "other.example.com",
        },
    )
    assert p2_resp.status_code == 200
    p2_id = p2_resp.json()["data"]["id"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                argocd_installed=True,
                cert_manager_installed=True,
                cnpg_installed=True,
                envoy_gateway_installed=True,
                kafka_operator_installed=True,
                nifikop_installed=True,
                doris_operator_installed=True,
                fdb_operator_installed=True,
                kube_prometheus_stack_installed=True,
            )
        )
        pg1 = PgSqlPlatform(name="pg-p1", title="PG 1", project_id=test_project["id"])
        pg2 = PgSqlPlatform(name="pg-p2", title="PG 2", project_id=p2_id)
        session.add(pg1)
        session.add(pg2)
        session.flush()
        session.add(PgSqlPlatformState(platform_id=pg1.id, status="online", active=True))
        session.add(PgSqlPlatformState(platform_id=pg2.id, status="error", active=True, message="Down"))
        session.commit()

    cluster_alerts = [
        {
            "name": "NodeMemoryHigh",
            "severity": "warning",
            "state": "active",
            "summary": "Node memory usage high",
            "description": "",
            "starts_at": "2026-12-05T06:00:00Z",
            "namespace": "monitoring",
            "labels": {"alertname": "NodeMemoryHigh", "severity": "warning", "namespace": "monitoring"},
            "source": "alertmanager",
        },
        {
            "name": "ClusterDiskPressure",
            "severity": "critical",
            "state": "active",
            "summary": "Disk pressure on node-1",
            "description": "",
            "starts_at": "2026-12-05T06:05:00Z",
            "namespace": "",
            "labels": {"alertname": "ClusterDiskPressure", "severity": "critical"},
            "source": "alertmanager",
        },
    ]

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=(cluster_alerts, True),
    ):
        resp = client.get(f"/api/v1/fleet/_overview?project_id={test_project['id']}")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["summary"]["services_total"] == 1
    assert data["summary"]["services_online"] == 1
    assert data["summary"]["services_error"] == 0
    assert data["summary"]["alerts_total"] == 2
    assert len(data["alerts"]) == 2


def test_fleet_overview_refresh_triggers_poll(
    client: TestClient, test_cluster: dict
):
    """Passing refresh=true schedules deduplicated cluster status polls."""
    with (
        patch(
            "citadel.service.fleet.service.schedule_k8s_cluster_poll",
            new_callable=AsyncMock,
            return_value=True,
        ) as mock_poll,
        patch(
            "citadel.service.fleet.service.fetch_cluster_alerts",
            return_value=([], False),
        ),
    ):
        resp = client.get("/api/v1/fleet/_overview?refresh=true")

    assert resp.status_code == 200
    mock_poll.assert_called_once_with(test_cluster["id"])


def test_fleet_overview_invalid_project_returns_404(client: TestClient):
    """Requesting overview for a non-existent project_id returns 404."""
    resp = client.get("/api/v1/fleet/_overview?project_id=999999")
    assert resp.status_code == 404


def test_fleet_overview_unsynced_project_on_online_cluster_needs_sync(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """A project with empty/unsynced sync_state on an online cluster appears in actions_required."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                argocd_installed=True,
                cert_manager_installed=True,
                cnpg_installed=True,
                envoy_gateway_installed=True,
                kafka_operator_installed=True,
                nifikop_installed=True,
                doris_operator_installed=True,
                fdb_operator_installed=True,
                kube_prometheus_stack_installed=True,
                integrations_status={
                    "argocd": {"status": "online"},
                    "cert_manager": {"status": "online"},
                    "cnpg": {"status": "online"},
                    "envoy_gateway": {"status": "online"},
                    "kafka_operator": {"status": "online"},
                    "nifikop": {"status": "online"},
                    "doris_operator": {"status": "online"},
                    "fdb_operator": {"status": "online"},
                    "kube_prometheus_stack": {"status": "online"},
                },
                sync_state={"status": "completed"},
            )
        )
        proj = session.exec(
            select(Project).where(Project.id == test_project["id"])
        ).one()
        proj.sync_state = {}
        session.add(proj)
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], False),
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["summary"]["projects_needing_sync"] == 1
    assert any(
        a["id"] == f"project-sync-{test_project['id']}"
        and a["category"] == "integration_sync"
        and a["target_route"] == f"/projects/{test_project['id']}"
        for a in data["actions_required"]
    )


def test_fleet_overview_project_scoping_with_auth_enabled(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Passing project_id with enable_auth=True does not raise UnboundLocalError for user."""
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        with client as c:
            login_resp = c.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "password123"},
            )
            assert login_resp.status_code == 200, login_resp.text
            token = login_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            with patch(
                "citadel.service.fleet.service.fetch_cluster_alerts",
                return_value=([], False),
            ):
                resp = c.get(
                    f"/api/v1/fleet/_overview?project_id={test_project['id']}",
                    headers=headers,
                )

            assert resp.status_code == 200, resp.text
            data = resp.json()["data"]
            assert len(data["clusters"]) == 1
            assert data["clusters"][0]["id"] == test_cluster["id"]
    finally:
        settings.enable_auth = old_auth


def test_fleet_overview_incompatible_stack_k8s_version(
    client: TestClient, test_cluster: dict
):
    """Fleet overview flags clusters whose k8s_version is incompatible with their assigned stack."""
    stack_resp = client.post(
        "/api/v1/stacks",
        json={
            "name": "fleet-locked-stack",
            "title": "Fleet Locked Stack",
            "version": "0.9.1-test",
            "supported_k8s_versions": ["1.31"],
            "configuration": {},
        },
    )
    assert stack_resp.status_code == 200, stack_resp.text
    stack_id = stack_resp.json()["data"]["id"]

    upd_resp = client.put(
        f"/api/v1/k8s_clusters/{test_cluster['id']}",
        json={"stack_id": stack_id},
    )
    assert upd_resp.status_code == 200, upd_resp.text

    engine = _get_sync_engine()
    with Session(engine) as session:
        status = K8sClusterStatus(
            k8s_cluster_id=test_cluster["id"],
            status="online",
            k8s_version="v1.29.0",
            node_count=1,
            nodes_status={"node-1": "Ready"},
        )
        session.add(status)
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], False),
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert len(data["clusters"]) == 1
    assert data["clusters"][0]["stack_k8s_compatible"] is False
    assert data["clusters"][0]["stack_supported_k8s_versions"] == ["1.31"]
    assert any(
        a["id"] == f"cluster-stack-compat-{test_cluster['id']}"
        and a["severity"] == "warning"
        and a["target_route"] == f"/k8s_clusters/{test_cluster['id']}"
        for a in data["actions_required"]
    )


def test_fleet_overview_outdated_cluster_integration_needs_sync(
    client: TestClient, test_cluster: dict
):
    """A cluster with outdated/drifted core integrations appears in actions_required for sidebar alerts."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                argocd_installed=True,
                cert_manager_installed=True,
                cnpg_installed=True,
                envoy_gateway_installed=True,
                kafka_operator_installed=True,
                nifikop_installed=True,
                doris_operator_installed=True,
                fdb_operator_installed=True,
                kube_prometheus_stack_installed=True,
                integrations_status={
                    "argocd": {"status": "outdated", "drifted": True},
                    "cert_manager": {"status": "online"},
                    "cnpg": {"status": "online"},
                    "envoy_gateway": {"status": "online"},
                    "kafka_operator": {"status": "online"},
                    "nifikop": {"status": "online"},
                    "doris_operator": {"status": "online"},
                    "fdb_operator": {"status": "online"},
                    "kube_prometheus_stack": {"status": "online"},
                },
                sync_state={"status": "completed"},
            )
        )
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], False),
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert any(
        a["id"] == f"cluster-sync-{test_cluster['id']}"
        and a["category"] == "integration_sync"
        and a["severity"] == "warning"
        and a["target_route"] == f"/k8s_clusters/{test_cluster['id']}"
        and "ArgoCD" in a["detail"]
        for a in data["actions_required"]
    )


def test_fleet_overview_drifted_project_integration_needs_sync(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """A completed project whose citadel_project_integrations ArgoCD Application drifted appears in actions_required."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                argocd_installed=True,
                cert_manager_installed=True,
                cnpg_installed=True,
                envoy_gateway_installed=True,
                kafka_operator_installed=True,
                nifikop_installed=True,
                doris_operator_installed=True,
                fdb_operator_installed=True,
                kube_prometheus_stack_installed=True,
                integrations_status={
                    "argocd": {"status": "online"},
                    "cert_manager": {"status": "online"},
                    "cnpg": {"status": "online"},
                    "envoy_gateway": {"status": "online"},
                    "kafka_operator": {"status": "online"},
                    "nifikop": {"status": "online"},
                    "doris_operator": {"status": "online"},
                    "fdb_operator": {"status": "online"},
                    "kube_prometheus_stack": {"status": "online"},
                },
                sync_state={"status": "completed"},
            )
        )
        proj = session.exec(
            select(Project).where(Project.id == test_project["id"])
        ).one()
        proj.sync_state = {"status": "completed"}
        session.add(proj)
        session.commit()

    drifted_apps = {
        f"{test_project['name']}-citadel-project-integrations": {
            "spec": {
                "source": {
                    "repoURL": "ghcr.io/dataxera/citadel/charts",
                    "chart": "citadel-project-integrations",
                    "targetRevision": "0.0.1",
                }
            }
        }
    }

    with (
        patch(
            "citadel.service.fleet.service.fetch_cluster_alerts",
            return_value=([], False),
        ),
        patch(
            "citadel.service.fleet.service._get_cluster_argo_apps_cached",
            return_value=drifted_apps,
        ),
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["summary"]["projects_needing_sync"] == 1
    assert any(
        a["id"] == f"project-sync-{test_project['id']}"
        and a["category"] == "integration_sync"
        and a["severity"] == "warning"
        and a["target_route"] == f"/projects/{test_project['id']}"
        for a in data["actions_required"]
    )


def test_fleet_overview_system_update_available_for_superadmin(client: TestClient):
    """Cached system update availability adds a system_update action for superadmins."""
    cached_update = {
        "check_status": "ok",
        "update_available": True,
        "latest_release": {
            "version": "99.0.0",
            "tag_name": "99.0.0",
            "channel": "stable",
            "prerelease": False,
            "chart_verified": True,
        },
        "available_releases": [],
        "checked_at": "2026-12-09T12:00:00+00:00",
        "error": None,
    }

    with patch(
        "citadel.service.fleet.service.get_cached_release_check",
        new_callable=AsyncMock,
        return_value=cached_update,
    ):
        resp = client.get("/api/v1/fleet/_overview")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert any(
        a["id"] == "system-update-99.0.0"
        and a["category"] == "system_update"
        and a["severity"] == "warning"
        and a["target_route"] == "/system/updates"
        and "99.0.0" in a["title"]
        for a in data["actions_required"]
    )


def test_fleet_overview_system_update_hidden_for_non_superadmin(client: TestClient):
    """Non-superadmin users do not see system_update actions in fleet overview."""
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        with client as c:
            admin_login = c.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "password123"},
            )
            assert admin_login.status_code == 200
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

            user_resp = c.post(
                "/api/v1/users",
                json={
                    "name": "regular_fleet_user",
                    "title": "Regular User",
                    "email": "regular_fleet_user@example.com",
                    "password": "Password123!",
                    "display_name": "Regular User",
                    "is_superadmin": False,
                },
                headers=admin_headers,
            )
            assert user_resp.status_code == 200, user_resp.text

            user_login = c.post(
                "/api/v1/auth/login",
                json={"username": "regular_fleet_user", "password": "Password123!"},
            )
            assert user_login.status_code == 200
            user_headers = {"Authorization": f"Bearer {user_login.json()['access_token']}"}

            cached_update = {
                "check_status": "ok",
                "update_available": True,
                "latest_release": {"version": "99.0.0", "tag_name": "99.0.0"},
            }
            with patch(
                "citadel.service.fleet.service.get_cached_release_check",
                new_callable=AsyncMock,
                return_value=cached_update,
            ):
                resp = c.get("/api/v1/fleet/_overview", headers=user_headers)

            assert resp.status_code == 200, resp.text
            data = resp.json()["data"]
            assert not any(
                a["category"] == "system_update" for a in data["actions_required"]
            )
    finally:
        settings.enable_auth = old_auth


def test_fleet_overview_excludes_decommissioned_services_from_errors(
    client: TestClient, test_cluster: dict, test_project: dict
):
    """Decommissioned platform services (active=False) are not treated as offline errors."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                k8s_version="v1.31.2",
                node_count=1,
                nodes_details=[{"name": "node-1", "status": "Ready", "conditions": []}],
                argocd_installed=True,
                cert_manager_installed=True,
                cnpg_installed=True,
                envoy_gateway_installed=True,
                kafka_operator_installed=True,
                nifikop_installed=True,
                doris_operator_installed=True,
                fdb_operator_installed=True,
                kube_prometheus_stack_installed=True,
                integrations_status={
                    "argocd": {"status": "online"},
                    "cert_manager": {"status": "online"},
                    "cnpg": {"status": "online"},
                    "envoy_gateway": {"status": "online"},
                    "kafka_operator": {"status": "online"},
                    "nifikop": {"status": "online"},
                    "doris_operator": {"status": "online"},
                    "fdb_operator": {"status": "online"},
                    "kube_prometheus_stack": {"status": "online"},
                },
                sync_state={"status": "completed"},
            )
        )

        proj = session.exec(
            select(Project).where(Project.id == test_project["id"])
        ).one()
        proj.sync_state = {"status": "completed"}
        session.add(proj)

        # Decommissioned PgSql service (human-triggered)
        pg_decomm = PgSqlPlatform(
            name="pg-decommissioned",
            title="Decommissioned PG",
            project_id=test_project["id"],
        )
        session.add(pg_decomm)
        session.flush()
        pg_decomm_id = pg_decomm.id
        session.add(
            PgSqlPlatformState(
                platform_id=pg_decomm_id,
                status="offline",
                active=False,
                message="Decommissioned",
            )
        )

        # Active Trino service that is unexpectedly offline (should still alert)
        trino_down = TrinoPlatform(
            name="trino-down",
            title="Down Trino",
            project_id=test_project["id"],
        )
        session.add(trino_down)
        session.flush()
        trino_down_id = trino_down.id
        session.add(
            TrinoPlatformState(
                platform_id=trino_down_id,
                status="offline",
                active=True,
                message="Coordinator unreachable",
            )
        )
        session.commit()

    with patch(
        "citadel.service.fleet.service.fetch_cluster_alerts",
        return_value=([], False),
    ):
        resp = client.get("/api/v1/fleet/_overview")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    pg_summary = next(p for p in data["platforms"] if p["key"] == "pgsql")
    assert pg_summary["offline"] == 0
    assert pg_summary["error"] == 0
    assert pg_summary["pending"] == 0
    assert pg_summary["decommissioned"] == 1
    assert pg_summary["unhealthy_instances"] == []

    trino_summary = next(p for p in data["platforms"] if p["key"] == "trino")
    assert trino_summary["offline"] == 1
    assert trino_summary["decommissioned"] == 0
    assert len(trino_summary["unhealthy_instances"]) == 1

    action_ids = {a["id"] for a in data["actions_required"]}
    assert f"svc-pgsql-{pg_decomm_id}" not in action_ids
    assert f"svc-trino-{trino_down_id}" in action_ids

    assert data["summary"]["services_total"] == 1
    assert data["summary"]["services_offline"] == 1
    assert data["summary"]["services_decommissioned"] == 1
    assert data["clusters"][0]["services_total"] == 1
    assert data["clusters"][0]["services_degraded"] == 1
