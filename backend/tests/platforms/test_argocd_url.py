# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_engine
from citadel.service.k8s_cluster.model import K8sClusterStatus


@pytest.mark.asyncio
async def test_platform_state_includes_argocd_url_when_active(
    client: TestClient, test_project: dict
):
    """GET /_state includes argocd_url for an active service when cluster has ArgoCD URL."""
    cluster_id = test_project["k8s_cluster_id"]
    engine = get_engine()
    async with AsyncSession(engine) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == cluster_id
            )
        )
        cluster_status = res.one_or_none()
        if not cluster_status:
            cluster_status = K8sClusterStatus(k8s_cluster_id=cluster_id)
            session.add(cluster_status)
        cluster_status.argocd_installed = True
        cluster_status.integrations_status = {
            "argocd": {
                "status": "online",
                "url": "https://argocd.example.com/",
            }
        }
        await session.commit()

    with (
        patch("citadel.platform_service.base.PlatformService.deploy", return_value=None),
        patch(
            "citadel.platform_service.pgsql.PgSqlPlatformService.poll_status",
            return_value=None,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.on_state_requested",
            return_value=None,
        ),
    ):
        resp = client.post(
            "/api/v1/platform/pgsql",
            json={
                "name": "argo-pg",
                "title": "Argo Postgres",
                "project_id": test_project["id"],
                "instances": 1,
                "storage_size": "2Gi",
            },
            headers={"X-Project-Id": str(test_project["id"])},
        )
        resp.raise_for_status()
        model_id = resp.json()["data"]["id"]

        state_resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            json={"status": "online", "active": True, "message": "Running"},
            headers={"X-Project-Id": str(test_project["id"])},
        )
        state_resp.raise_for_status()

        get_resp = client.get(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        get_resp.raise_for_status()
        data = get_resp.json()
        assert (
            data.get("argocd_url")
            == "https://argocd.example.com/applications/argocd/argo-pg"
        )


@pytest.mark.asyncio
async def test_platform_state_omits_argocd_url_when_inactive_or_missing_url(
    client: TestClient, test_project: dict
):
    """GET /_state omits argocd_url when service is inactive or cluster has no ArgoCD URL."""
    cluster_id = test_project["k8s_cluster_id"]
    engine = get_engine()
    async with AsyncSession(engine) as session:
        res = await session.exec(
            select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == cluster_id
            )
        )
        cluster_status = res.one_or_none()
        if cluster_status:
            cluster_status.integrations_status = {"argocd": {"status": "online"}}
            await session.commit()

    with (
        patch("citadel.platform_service.base.PlatformService.deploy", return_value=None),
        patch(
            "citadel.platform_service.base.PlatformService.decommission",
            return_value=None,
        ),
        patch(
            "citadel.platform_service.pgsql.PgSqlPlatformService.poll_status",
            return_value=None,
        ),
        patch(
            "citadel.platform_service.base.PlatformService.on_state_requested",
            return_value=None,
        ),
    ):
        resp = client.post(
            "/api/v1/platform/pgsql",
            json={
                "name": "argo-pg-missing",
                "title": "Argo Postgres Missing",
                "project_id": test_project["id"],
                "instances": 1,
                "storage_size": "2Gi",
            },
            headers={"X-Project-Id": str(test_project["id"])},
        )
        resp.raise_for_status()
        model_id = resp.json()["data"]["id"]

        # Inactive state should not include argocd_url
        state_resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            json={"status": "offline", "active": False, "message": "Stopped"},
            headers={
                "X-Project-Id": str(test_project["id"]),
                "X-RESOURCE-NAME": "argo-pg-missing",
            },
        )
        state_resp.raise_for_status()

        get_resp = client.get(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        get_resp.raise_for_status()
        assert "argocd_url" not in get_resp.json()

        # Active state without cluster ArgoCD URL should omit argocd_url
        state_resp = client.post(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            json={"status": "online", "active": True, "message": "Running"},
            headers={"X-Project-Id": str(test_project["id"])},
        )
        state_resp.raise_for_status()

        get_resp = client.get(
            f"/api/v1/platform/pgsql/{model_id}/_state",
            headers={"X-Project-Id": str(test_project["id"])},
        )
        get_resp.raise_for_status()
        assert "argocd_url" not in get_resp.json()
