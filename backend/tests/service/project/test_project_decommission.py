# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from kubernetes.client.rest import ApiException
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_engine
from citadel.service.k8s_cluster.model import K8sClusterStatus
from citadel.service.project.model import Project


def _create_cluster_and_project(
    client: TestClient, suffix: str, ingress_domain: str = "apps.example.com"
) -> tuple[dict, dict]:
    """Create an in-cluster K8sCluster and a Project via the API."""
    c_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": f"decomm-cluster-{suffix}",
            "title": f"Decomm Cluster {suffix}",
            "type": "in-cluster",
        },
    )
    assert c_resp.status_code == 200
    cluster = c_resp.json()["data"]

    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": f"decomm-proj-{suffix}",
            "title": f"Decomm Proj {suffix}",
            "k8s_cluster_id": cluster["id"],
            "k8s_namespace": f"decomm-ns-{suffix}",
            "ingress_domain": ingress_domain,
        },
    )
    assert p_resp.status_code == 200
    project = p_resp.json()["data"]
    return cluster, project


def _mock_k8s_online():
    """Return mocked CoreV1Api and CustomObjectsApi reporting all integrations online."""
    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs")),
            SimpleNamespace(metadata=SimpleNamespace(name="container-registries")),
        ]
    )

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "appprojects":
            return {"metadata": {"name": name}}
        if plural == "issuers":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        if plural == "gateways":
            return {"status": {"conditions": [{"type": "Programmed", "status": "True"}]}}
        if plural == "certificates":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        if plural == "applications":
            return {
                "status": {
                    "health": {"status": "Healthy"},
                    "sync": {"status": "Synced"},
                }
            }
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object
    return mock_core_v1, mock_custom_api


def test_decommission_project_requires_resource_name_header(client: TestClient):
    """Decommissioning a project requires X-RESOURCE-NAME matching project.name."""
    _, project = _create_cluster_and_project(client, "header")

    resp_missing = client.post(f"/api/v1/projects/{project['id']}/_decommission")
    assert resp_missing.status_code == 422

    resp_wrong = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": "wrong-name"},
    )
    assert resp_wrong.status_code == 422


@pytest.mark.asyncio
async def test_decommission_project_deletes_integrations_in_reverse_order(
    client: TestClient,
):
    """Decommissioning deletes ArgoCD Application, AppProject, Namespace, and other resources in reverse order."""
    cluster, project = _create_cluster_and_project(client, "reverse")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        proj_row = await session.get(Project, project["id"])
        proj_row.sync_state = {"status": "completed"}
        flag_modified(proj_row, "sync_state")
        await session.commit()

    deleted_resources: list[tuple[str, str, str | None]] = []

    def _get_resource(api_version=None, kind=None):
        res_mock = MagicMock()
        res_mock.namespaced = kind != "Namespace"

        def _delete(name=None, namespace=None, **kwargs):
            deleted_resources.append((kind, name, namespace))

        res_mock.delete.side_effect = _delete
        return res_mock

    mock_dynamic_client = MagicMock()
    mock_dynamic_client.resources.get.side_effect = _get_resource

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        resp = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )

    assert resp.status_code == 200, resp.json()
    assert resp.json() == {"status": "success"}

    kinds_and_names = [(k, n, ns) for k, n, ns in deleted_resources]
    # ArgoCD Application must be deleted before AppProject, and Namespace must be deleted last
    app_idx = kinds_and_names.index(
        ("Application", f"{project['name']}-citadel-project-integrations", "argocd")
    )
    app_proj_idx = kinds_and_names.index(("AppProject", project["name"], "argocd"))
    ns_idx = kinds_and_names.index(("Namespace", project["k8s_namespace"], None))

    assert app_idx < app_proj_idx < ns_idx
    assert ns_idx == len(kinds_and_names) - 1

    # Verify sync_state was updated to decommissioned
    async with AsyncSession(engine) as session:
        proj_row = await session.get(Project, project["id"])
        assert proj_row.sync_state.get("status") == "decommissioned"


@pytest.mark.asyncio
async def test_decommission_project_ignores_404(client: TestClient):
    """Decommissioning skips resources that return 404 NotFound."""
    cluster, project = _create_cluster_and_project(client, "404")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        await session.commit()

    def _get_resource(api_version=None, kind=None):
        res_mock = MagicMock()
        res_mock.namespaced = kind != "Namespace"
        res_mock.delete.side_effect = ApiException(status=404)
        return res_mock

    mock_dynamic_client = MagicMock()
    mock_dynamic_client.resources.get.side_effect = _get_resource

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        resp = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )

    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_decommission_project_blocked_by_active_platform_service(
    client: TestClient,
):
    """Decommissioning is blocked when an active platform service exists in the project."""
    cluster, project = _create_cluster_and_project(client, "active-plat")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        await session.commit()

    headers_p = {"X-Project-ID": str(project["id"])}
    with patch(
        "citadel.platform_service.base.PlatformService._deploy_to_cluster",
        return_value=None,
    ):
        plat_resp = client.post(
            "/api/v1/platform/pgsql",
            json={
                "name": "pg-active-block",
                "title": "PG Active Block",
                "instances": 1,
                "project_id": project["id"],
            },
            headers=headers_p,
        )
        plat = plat_resp.json()["data"]

        client.post(
            f"/api/v1/platform/pgsql/{plat['id']}/_state",
            json={"active": True, "status": "online"},
            headers=headers_p,
        )

    resp = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert resp.status_code == 422
    assert "active platform service" in str(resp.json()["detail"]).lower()


@pytest.mark.asyncio
async def test_decommission_unreachable_cluster_requires_force(client: TestClient):
    """Decommissioning an unreachable cluster fails unless force=True."""
    cluster, project = _create_cluster_and_project(client, "unreach")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=cluster["id"],
                status="error",
                message="connection refused",
            )
        )
        proj_row = await session.get(Project, project["id"])
        proj_row.sync_state = {"status": "completed"}
        flag_modified(proj_row, "sync_state")
        await session.commit()

    resp_no_force = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert resp_no_force.status_code == 422
    assert "unreachable" in str(resp_no_force.json()["detail"]).lower()

    resp_force = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        json={"force": True},
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert resp_force.status_code == 200

    # After force decommission, delete is allowed even though cluster is unreachable
    del_resp = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_resp.status_code == 200


@pytest.mark.asyncio
async def test_delete_project_blocked_when_integrations_active_then_allowed_after_decommission(
    client: TestClient,
):
    """Deleting a project is blocked while integrations are active, and succeeds after decommission."""
    cluster, project = _create_cluster_and_project(client, "lifecycle")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        proj_row = await session.get(Project, project["id"])
        proj_row.sync_state = {"status": "completed"}
        flag_modified(proj_row, "sync_state")
        await session.commit()

    mock_core_v1, mock_custom_api = _mock_k8s_online()

    # 1. _state should report active=True
    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        state_resp = client.get(f"/api/v1/projects/{project['id']}/_state")
        assert state_resp.status_code == 200
        assert state_resp.json()["active"] is True

        # 2. DELETE without decommission must fail
        del_resp = client.delete(
            f"/api/v1/projects/{project['id']}",
            headers={"X-RESOURCE-NAME": project["name"]},
        )
        assert del_resp.status_code == 422
        assert "decommission" in str(del_resp.json()["detail"]).lower()

    # 3. Decommission the project
    mock_dynamic_client = MagicMock()
    res_mock = MagicMock()
    res_mock.namespaced = True
    mock_dynamic_client.resources.get.return_value = res_mock

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        decomm_resp = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )
        assert decomm_resp.status_code == 200

    # 4. _state should now report active=False even if namespace is still Terminating
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Terminating")
    )
    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        state_after = client.get(f"/api/v1/projects/{project['id']}/_state")
        assert state_after.status_code == 200
        assert state_after.json()["active"] is False

        # 5. DELETE now succeeds
    del_after = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_after.status_code == 200


@pytest.mark.asyncio
async def test_delete_project_blocked_when_not_decommissioned_even_if_cluster_status_unknown(
    client: TestClient,
):
    """Deleting a cluster-linked project is always blocked until sync_state is decommissioned."""
    _, project = _create_cluster_and_project(client, "no-decomm")

    del_resp = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_resp.status_code == 422
    assert "decommission" in str(del_resp.json()["detail"]).lower()

    decomm_resp = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": project["name"]},
        json={"force": True},
    )
    assert decomm_resp.status_code == 200

    del_after = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_after.status_code == 200


@pytest.mark.asyncio
async def test_decommission_clears_stuck_appproject_finalizers(client: TestClient):
    """Decommissioning clears finalizers on AppProject if it remains stuck in Terminating."""
    cluster, project = _create_cluster_and_project(client, "finalizer")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        await session.commit()

    patched_appprojects: list[tuple[str, str | None, dict]] = []

    def _get_resource(api_version=None, kind=None):
        res_mock = MagicMock()
        res_mock.namespaced = kind != "Namespace"
        if kind == "AppProject":
            res_mock.get.return_value = SimpleNamespace(
                metadata=SimpleNamespace(
                    finalizers=["resources-finalizer.argocd.argoproj.io"]
                )
            )

            def _patch(name=None, namespace=None, body=None, content_type=None):
                patched_appprojects.append((name, namespace, body))

            res_mock.patch.side_effect = _patch
        else:
            res_mock.get.side_effect = ApiException(status=404)
        return res_mock

    mock_dynamic_client = MagicMock()
    mock_dynamic_client.resources.get.side_effect = _get_resource

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        resp = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )

    assert resp.status_code == 200
    assert patched_appprojects == [
        (project["name"], "argocd", {"metadata": {"finalizers": None}})
    ]


@pytest.mark.asyncio
async def test_decommission_and_delete_project_blocked_by_undeleted_platform_service(
    client: TestClient,
):
    """Decommissioning and deleting a project are blocked while an inactive platform service still exists."""
    cluster, project = _create_cluster_and_project(client, "undel-plat")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        await session.commit()

    headers_p = {"X-Project-ID": str(project["id"])}
    plat_resp = client.post(
        "/api/v1/platform/pgsql",
        json={
            "name": "pg-undeleted",
            "title": "PG Undeleted",
            "instances": 1,
            "project_id": project["id"],
        },
        headers=headers_p,
    )
    assert plat_resp.status_code == 200, plat_resp.json()
    plat = plat_resp.json()["data"]

    # Decommissioning must be blocked even though the platform service is not active
    decomm_resp = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert decomm_resp.status_code == 422
    assert "must be deleted first" in str(decomm_resp.json()["detail"]).lower()

    # Deleting the project must also be blocked
    del_resp = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_resp.status_code == 422

    # Once the platform service is deleted, decommission and delete both succeed
    del_plat_resp = client.delete(
        f"/api/v1/platform/pgsql/{plat['id']}",
        headers={"X-RESOURCE-NAME": plat["name"], **headers_p},
    )
    assert del_plat_resp.status_code == 200, del_plat_resp.json()

    mock_dynamic_client = MagicMock()
    res_mock = MagicMock()
    res_mock.namespaced = True
    mock_dynamic_client.resources.get.return_value = res_mock

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        decomm_after = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )
        assert decomm_after.status_code == 200, decomm_after.json()

    del_after = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_after.status_code == 200, del_after.json()


@pytest.mark.asyncio
async def test_decommission_and_delete_project_blocked_by_project_local_user(
    client: TestClient,
):
    """Decommissioning and deleting a project are blocked while a project local user still exists."""
    cluster, project = _create_cluster_and_project(client, "local-user")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online"))
        await session.commit()

    headers_p = {"X-Project-ID": str(project["id"])}
    user_resp = client.post(
        "/api/v1/project-local-users",
        json={
            "username": "proj-user-1",
            "email": "proj-user-1@example.com",
            "password": "Password123!",
            "password_confirm": "Password123!",
            "project_id": project["id"],
        },
        headers=headers_p,
    )
    assert user_resp.status_code == 200, user_resp.json()
    local_user = user_resp.json()["data"]

    # Decommissioning must be blocked
    decomm_resp = client.post(
        f"/api/v1/projects/{project['id']}/_decommission",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert decomm_resp.status_code == 422
    assert "must be deleted first" in str(decomm_resp.json()["detail"]).lower()

    # Deleting must be blocked
    del_resp = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_resp.status_code == 422
    assert "must be deleted first" in str(del_resp.json()["detail"]).lower()

    # Once the local user is deleted, decommission and delete both succeed
    del_user_resp = client.delete(
        f"/api/v1/project-local-users/{local_user['id']}",
        headers={"X-RESOURCE-NAME": local_user["username"], **headers_p},
    )
    assert del_user_resp.status_code == 200, del_user_resp.json()

    mock_dynamic_client = MagicMock()
    res_mock = MagicMock()
    res_mock.namespaced = True
    mock_dynamic_client.resources.get.return_value = res_mock

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic_client),
    ):
        decomm_after = client.post(
            f"/api/v1/projects/{project['id']}/_decommission",
            headers={"X-RESOURCE-NAME": project["name"]},
        )
        assert decomm_after.status_code == 200, decomm_after.json()

    del_after = client.delete(
        f"/api/v1/projects/{project['id']}",
        headers={"X-RESOURCE-NAME": project["name"]},
    )
    assert del_after.status_code == 200, del_after.json()
