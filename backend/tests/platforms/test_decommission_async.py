# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from citadel.config import settings
from citadel.platform_service.pgsql import PgSqlPlatformState, PgSqlPlatformService


def _setup_project_and_pgsql(client: TestClient, test_project: dict, name: str) -> int:
    """Configure test_project with a kubeconfig and create a PgSqlPlatform model."""
    project_update = {
        "name": test_project["name"],
        "title": test_project["title"],
        "description": test_project["description"],
        "k8s_cluster_id": test_project["k8s_cluster_id"],
        "k8s_cluster_type": "remote",
        "k8s_cluster_kubeconfig": 'apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\ncurrent-context: ""\nusers: []',
    }
    resp = client.put(
        f"/api/v1/projects/{test_project['id']}",
        json=project_update,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()

    model_data = {
        "name": name,
        "title": f"Title {name}",
        "project_id": test_project["id"],
        "instances": 1,
        "storage_size": "1Gi",
    }
    resp = client.post(
        "/api/v1/platform/pgsql",
        json=model_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    model_id = resp.json()["data"]["id"]

    engine = create_engine(settings.db_uri)
    with Session(engine) as session:
        state = PgSqlPlatformState(
            platform_id=model_id,
            status="online",
            active=True,
            message="Phase: Cluster in healthy state, Instances: 1/1",
        )
        session.add(state)
        session.commit()

    return model_id


def test_decommission_enters_decommissioning_when_resources_remain(
    client: TestClient, test_project
):
    """Decommission sets status='decommissioning' and active=True when K8s resources still exist."""
    name = "pg-async-decomm-1"
    model_id = _setup_project_and_pgsql(client, test_project, name)

    with (
        patch(
            "citadel.platform_service.base.PlatformService._decommission_from_cluster",
            new_callable=AsyncMock,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc1",
        ),
        patch(
            "citadel.platform_service.base.PlatformService._check_decommission_remaining",
            new_callable=AsyncMock,
            return_value=["Service/svc1", "Pod/pg-async-decomm-1-1"],
        ),
        patch(
            "citadel.platform_service.base.schedule_platform_poll",
            new_callable=AsyncMock,
        ) as mock_sched,
    ):
        resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_decommission",
            headers={
                "X-Project-Id": str(test_project["id"]),
                "X-RESOURCE-NAME": name,
            },
        )
        resp.raise_for_status()
        mock_sched.assert_awaited_once()

    # Verify state is decommissioning and still active
    with patch(
        "citadel.platform_service.base.schedule_platform_poll",
        new_callable=AsyncMock,
    ):
        state_resp = client.get(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        state_resp.raise_for_status()
        state_data = state_resp.json()

    assert state_data["status"] == "decommissioning"
    assert state_data["active"] is True
    assert "2 resource(s)" in state_data["message"]

    # Delete must still be blocked while decommissioning
    del_resp = client.delete(
        f"/api/v1/platform/pgsql/{model_id}",
        headers={
            "X-Project-Id": str(test_project["id"]),
            "X-RESOURCE-NAME": name,
        },
    )
    assert del_resp.status_code == 422

    # Deploy must be blocked while decommissioning
    deploy_resp = client.post(
        f"/api/v1/platform/pgsql/{model_id}/_deploy",
        headers={"X-Project-Id": str(test_project["id"])},
    )
    assert deploy_resp.status_code == 422


def test_poll_status_finalizes_decommissioning_when_resources_gone(
    client: TestClient, test_project
):
    """_refresh / poll_status keeps decommissioning while resources remain, and clears state once gone."""
    name = "pg-async-decomm-2"
    model_id = _setup_project_and_pgsql(client, test_project, name)

    # Put into decommissioning state
    with (
        patch(
            "citadel.platform_service.base.PlatformService._decommission_from_cluster",
            new_callable=AsyncMock,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc2",
        ),
        patch(
            "citadel.platform_service.base.PlatformService._check_decommission_remaining",
            new_callable=AsyncMock,
            return_value=["Pod/pg-async-decomm-2-1"],
        ),
        patch(
            "citadel.platform_service.base.schedule_platform_poll",
            new_callable=AsyncMock,
        ),
    ):
        client.post(
            f"/api/v1/platform/pgsql/{model_id}/_decommission",
            headers={
                "X-Project-Id": str(test_project["id"]),
                "X-RESOURCE-NAME": name,
            },
        ).raise_for_status()

    # 1. Poll while 1 pod still remains -> stays decommissioning, poller NOT called
    with (
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc2",
        ),
        patch(
            "citadel.platform_service.base.PlatformService._check_decommission_remaining",
            new_callable=AsyncMock,
            return_value=["Pod/pg-async-decomm-2-1"],
        ),
        patch(
            "citadel.platform_service.pgsql.poller.PgSQLPoller.poll",
            new_callable=AsyncMock,
        ) as mock_poller,
    ):
        ref_resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_refresh",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        ref_resp.raise_for_status()
        mock_poller.assert_not_awaited()
        assert ref_resp.json()["status"] == "decommissioning"
        assert ref_resp.json()["active"] is True

    # 2. Poll when all resources are gone -> transitions to offline & active=False
    with (
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc2",
        ),
        patch(
            "citadel.platform_service.base.PlatformService._check_decommission_remaining",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "citadel.platform_service.pgsql.poller.PgSQLPoller.poll",
            new_callable=AsyncMock,
        ) as mock_poller,
    ):
        ref_resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_refresh",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        ref_resp.raise_for_status()
        mock_poller.assert_not_awaited()
        data = ref_resp.json()
        assert data["status"] == "offline"
        assert data["active"] is False
        assert data["message"] == "Decommissioned"


def test_force_decommission_immediately_clears_decommissioning_state(
    client: TestClient, test_project
):
    """Calling _decommission with force=True while decommissioning immediately marks offline."""
    name = "pg-async-decomm-force"
    model_id = _setup_project_and_pgsql(client, test_project, name)

    # First enter decommissioning
    with (
        patch(
            "citadel.platform_service.base.PlatformService._decommission_from_cluster",
            new_callable=AsyncMock,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc3",
        ),
        patch(
            "citadel.platform_service.base.PlatformService._check_decommission_remaining",
            new_callable=AsyncMock,
            return_value=["Service/svc3"],
        ),
        patch(
            "citadel.platform_service.base.schedule_platform_poll",
            new_callable=AsyncMock,
        ),
    ):
        client.post(
            f"/api/v1/platform/pgsql/{model_id}/_decommission",
            headers={
                "X-Project-Id": str(test_project["id"]),
                "X-RESOURCE-NAME": name,
            },
        ).raise_for_status()

    # Now force decommission even while resources remain
    with (
        patch(
            "citadel.platform_service.base.PlatformService._decommission_from_cluster",
            new_callable=AsyncMock,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.render_manifests",
            return_value="apiVersion: v1\nkind: Service\nmetadata:\n  name: svc3",
        ),
    ):
        resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_decommission",
            json={"force": True},
            headers={
                "X-Project-Id": str(test_project["id"]),
                "X-RESOURCE-NAME": name,
            },
        )
        resp.raise_for_status()

    state_resp = client.get(
        f"/api/v1/platform/pgsql/{model_id}/_state",
        headers={"X-Project-Id": str(test_project["id"])},
    )
    state_resp.raise_for_status()
    assert state_resp.json()["status"] == "offline"
    assert state_resp.json()["active"] is False
