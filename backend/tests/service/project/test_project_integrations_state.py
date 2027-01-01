# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from kubernetes.client.rest import ApiException

from citadel.fw.model import get_engine
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterStatus, K8sClusterType
from citadel.service.project.model import Project
from sqlmodel.ext.asyncio.session import AsyncSession
import pytest


def _make_project_and_cluster_sync(client: TestClient, suffix: str, ingress_domain: str = "apps.example.com"):
    """Helper to create a cluster and project via API."""
    c_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": f"integ-cluster-{suffix}",
            "title": f"Integ Cluster {suffix}",
            "type": "in-cluster",
        },
    )
    assert c_resp.status_code == 200
    cluster = c_resp.json()["data"]

    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": f"integ-proj-{suffix}",
            "title": f"Integ Proj {suffix}",
            "k8s_cluster_id": cluster["id"],
            "k8s_namespace": f"ip-{suffix}"[:16],
            "ingress_domain": ingress_domain,
        },
    )
    assert p_resp.status_code == 200
    project = p_resp.json()["data"]
    return cluster, project


@pytest.mark.asyncio
async def test_project_state_integrations_all_online(client: TestClient):
    """Project _state reports all project integrations as online when present and ready."""
    cluster, project = _make_project_and_cluster_sync(client, "online")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        status_row = K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online")
        session.add(status_row)
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs"))]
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
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    data = resp.json()
    integrations = data["integrations_status"]
    for key in (
        "namespace",
        "argocd_project",
        "self_signed_issuer",
        "trusted_certs",
        "envoy_gateway",
        "wildcard_certificate",
    ):
        assert integrations[key]["status"] == "online", f"Expected {key} online, got {integrations[key]}"


@pytest.mark.asyncio
async def test_project_state_integrations_missing_are_offline(client: TestClient):
    """Project _state reports missing integrations as offline when k8s resources return 404."""
    cluster, project = _make_project_and_cluster_sync(client, "offline")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        status_row = K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online")
        session.add(status_row)
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.side_effect = ApiException(status=404)
    mock_core_v1.list_namespaced_service.side_effect = ApiException(status=404)
    mock_core_v1.list_namespaced_secret.side_effect = ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = ApiException(status=404)

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    data = resp.json()
    integrations = data["integrations_status"]
    for key in (
        "namespace",
        "argocd_project",
        "self_signed_issuer",
        "trusted_certs",
        "envoy_gateway",
        "wildcard_certificate",
    ):
        assert integrations[key]["status"] == "offline", f"Expected {key} offline, got {integrations[key]}"


@pytest.mark.asyncio
async def test_project_state_integrations_pending_states(client: TestClient):
    """Project _state reports provisioning issuer/gateway/certificate as pending."""
    cluster, project = _make_project_and_cluster_sync(client, "pending")

    engine = get_engine()
    async with AsyncSession(engine) as session:
        status_row = K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online")
        session.add(status_row)
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs"))]
    )

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "appprojects":
            return {"metadata": {"name": name}}
        if plural == "issuers":
            return {"status": {"conditions": [{"type": "Ready", "status": "False", "reason": "Pending"}]}}
        if plural == "gateways":
            return {"status": {"conditions": [{"type": "Accepted", "status": "True"}]}}
        if plural == "certificates":
            return {"status": {"conditions": [{"type": "Ready", "status": "False", "message": "Issuing"}]}}
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    integrations = resp.json()["integrations_status"]
    assert integrations["namespace"]["status"] == "online"
    assert integrations["argocd_project"]["status"] == "online"
    assert integrations["trusted_certs"]["status"] == "online"
    assert integrations["self_signed_issuer"]["status"] == "pending"
    assert integrations["envoy_gateway"]["status"] == "pending"
    assert integrations["wildcard_certificate"]["status"] == "pending"


def test_project_sync_action_initializes_sync_state(client: TestClient):
    """Triggering sync_project_integrations persists initial sync_state and exposes it via _state."""
    _, project = _make_project_and_cluster_sync(client, "syncinit")

    with patch("citadel.tasks.project_tasks.sync_project_integrations_task.delay") as mock_delay:
        resp = client.post(
            f"/api/v1/projects/{project['id']}/_actions",
            json={"action": "sync_project_integrations"},
        )
    assert resp.status_code == 200
    mock_delay.assert_called_once_with(project["id"])

    state_resp = client.get(f"/api/v1/projects/{project['id']}/_state")
    assert state_resp.status_code == 200
    sync_state = state_resp.json()["sync_state"]
    assert sync_state["status"] == "in_progress"
    assert sync_state["total"] == 8
    assert sync_state["completed"] == 0
    for key in (
        "namespace",
        "argocd_project",
        "self_signed_issuer",
        "trusted_certs",
        "envoy_gateway",
        "wildcard_certificate",
        "citadel_project_integrations",
    ):
        assert sync_state["tasks"][key]["status"] == "pending"


@pytest.mark.asyncio
async def test_project_sync_action_run_completes_all_steps(client: TestClient):
    """Running SyncProjectIntegrationsAction updates sync_state to completed with logs."""
    from citadel.service.project.actions import SyncProjectIntegrationsAction

    _, project_data = _make_project_and_cluster_sync(client, "syncok")

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])
        mock_svc = MagicMock()
        mock_svc.session = session
        mock_svc.request = MagicMock()

        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_proc = MagicMock()
            mock_proc.returncode = 0
            mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
                return_value=(b"configured\n", b"")
            )
            mock_exec.return_value = mock_proc

            action = SyncProjectIntegrationsAction(project, mock_svc)
            action.session = session
            await action.run()

    state_resp = client.get(f"/api/v1/projects/{project_data['id']}/_state")
    assert state_resp.status_code == 200
    sync_state = state_resp.json()["sync_state"]
    assert sync_state["status"] == "completed"
    assert sync_state["completed"] == 8
    for key in (
        "namespace",
        "argocd_project",
        "self_signed_issuer",
        "trusted_certs",
        "envoy_gateway",
        "wildcard_certificate",
    ):
        assert sync_state["tasks"][key]["status"] == "completed"
        assert "configured" in (sync_state["tasks"][key]["logs"] or "")


@pytest.mark.asyncio
async def test_project_sync_action_run_marks_remaining_failed_on_error(client: TestClient):
    """If a sync step fails, sync_state transitions to error and remaining pending tasks are failed."""
    from citadel.service.project.actions import SyncProjectIntegrationsAction

    _, project_data = _make_project_and_cluster_sync(client, "syncerr")

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])
        mock_svc = MagicMock()
        mock_svc.session = session
        mock_svc.request = MagicMock()

        call_count = 0

        async def _communicate():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return (b"namespace created\n", b"")
            return (b"", b"error: argocd CRD missing")

        with patch("asyncio.create_subprocess_exec") as mock_exec:
            def _make_proc(*args, **kwargs):
                proc = MagicMock()
                proc.returncode = 0 if call_count == 0 else 1
                proc.communicate = _communicate
                return proc

            mock_exec.side_effect = _make_proc

            action = SyncProjectIntegrationsAction(project, mock_svc)
            action.session = session
            with pytest.raises(RuntimeError, match="argocd CRD missing"):
                await action.run()

    state_resp = client.get(f"/api/v1/projects/{project_data['id']}/_state")
    assert state_resp.status_code == 200
    sync_state = state_resp.json()["sync_state"]
    assert sync_state["status"] == "error"
    assert sync_state["completed"] == 1
    assert sync_state["tasks"]["namespace"]["status"] == "completed"
    assert sync_state["tasks"]["argocd_project"]["status"] == "failed"
    assert "argocd CRD missing" in (sync_state["tasks"]["argocd_project"]["message"] or "")
    assert sync_state["tasks"]["self_signed_issuer"]["status"] == "failed"
    assert sync_state["tasks"]["self_signed_issuer"]["message"] == "Skipped due to earlier error"


@pytest.mark.asyncio
async def test_sync_project_integrations_task_marks_error_on_crash(client: TestClient):
    """_sync_project_integrations_task marks sync_state as error if namespace step fails."""
    from citadel.tasks.project_tasks import _sync_project_integrations_task

    _, project_data = _make_project_and_cluster_sync(client, "taskcrash")

    with patch("citadel.tasks.project_tasks.sync_project_integrations_task.delay"):
        resp = client.post(
            f"/api/v1/projects/{project_data['id']}/_actions",
            json={"action": "sync_project_integrations"},
        )
    assert resp.status_code == 200

    with (
        patch("citadel.tasks.project_tasks.acquire_task_lock", return_value=True),
        patch("citadel.tasks.project_tasks.release_task_lock"),
        patch(
            "citadel.tasks.project_tasks.run_with_lock_heartbeat",
            side_effect=RuntimeError("worker crash"),
        ),
    ):
        await _sync_project_integrations_task(project_data["id"])

    state_resp = client.get(f"/api/v1/projects/{project_data['id']}/_state")
    assert state_resp.status_code == 200
    sync_state = state_resp.json()["sync_state"]
    assert sync_state["status"] == "error"
    assert sync_state["tasks"]["namespace"]["status"] == "failed"
    assert "worker crash" in (sync_state["tasks"]["namespace"]["message"] or "")
    assert sync_state["tasks"]["argocd_project"]["status"] == "failed"


def test_project_resume_sync_action(client: TestClient):
    """resume_sync_project_integrations is available when in_progress and triggers recovery."""
    _, project = _make_project_and_cluster_sync(client, "resume")

    # Initially not in_progress, so resume action should not be available
    actions_before = client.get(f"/api/v1/projects/{project['id']}/_actions").json()["actions"]
    assert "resume_sync_project_integrations" not in actions_before

    # Trigger initial sync
    with patch("citadel.tasks.project_tasks.sync_project_integrations_task.delay"):
        resp = client.post(
            f"/api/v1/projects/{project['id']}/_actions",
            json={"action": "sync_project_integrations"},
        )
    assert resp.status_code == 200

    # Now resume action should be available and trigger recover_stuck_project_sync_tasks
    actions_during = client.get(f"/api/v1/projects/{project['id']}/_actions").json()["actions"]
    assert "resume_sync_project_integrations" in actions_during

    with patch("citadel.tasks.project_tasks.recover_stuck_project_sync_tasks.delay") as mock_recover:
        resume_resp = client.post(
            f"/api/v1/projects/{project['id']}/_actions",
            json={"action": "resume_sync_project_integrations"},
        )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["message"] == "Project integrations synchronization resumed."
    mock_recover.assert_called_once_with(stale_seconds=0, project_id=project["id"])


@pytest.mark.asyncio
async def test_project_resume_sync_action_from_error_state(client: TestClient):
    """resume_sync_project_integrations is available when sync_state is error and resets failed tasks."""
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.service.project.model import Project

    _, project = _make_project_and_cluster_sync(client, "resume-err")
    pid = project["id"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        proj = await session.get(Project, pid)
        proj.sync_state = {
            "status": "error",
            "total": 2,
            "completed": 1,
            "tasks": {
                "namespace": {"status": "completed", "label": "Namespace"},
                "argocd_project": {"status": "failed", "label": "ArgoCD Project", "message": "Timeout"},
            },
        }
        flag_modified(proj, "sync_state")
        session.add(proj)
        await session.commit()

    actions_err = client.get(f"/api/v1/projects/{pid}/_actions").json()["actions"]
    assert "resume_sync_project_integrations" in actions_err

    with patch("citadel.tasks.project_tasks.recover_stuck_project_sync_tasks.delay") as mock_recover:
        resume_resp = client.post(
            f"/api/v1/projects/{pid}/_actions",
            json={"action": "resume_sync_project_integrations"},
        )
    assert resume_resp.status_code == 200
    mock_recover.assert_called_once_with(stale_seconds=0, project_id=pid)

    async with AsyncSession(engine) as session:
        proj = await session.get(Project, pid)
        assert proj.sync_state["status"] == "in_progress"
        assert proj.sync_state["tasks"]["namespace"]["status"] == "completed"
        assert proj.sync_state["tasks"]["argocd_project"]["status"] == "pending"


@pytest.mark.asyncio
async def test_project_sync_orchestrator_and_subtasks_flow(client: TestClient):
    """Orchestrator runs namespace first, dispatches subtasks, and subtasks complete sync_state."""
    from citadel.tasks.project_tasks import (
        _sync_project_integration_task,
        _sync_project_integrations_task,
    )

    _, project_data = _make_project_and_cluster_sync(client, "orchflow")
    pid = project_data["id"]

    with patch("citadel.tasks.project_tasks.sync_project_integrations_task.delay"):
        resp = client.post(
            f"/api/v1/projects/{pid}/_actions",
            json={"action": "sync_project_integrations"},
        )
    assert resp.status_code == 200

    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.communicate = pytest.importorskip("unittest.mock").AsyncMock(
        return_value=(b"configured\n", b"")
    )

    dispatched_keys = []

    with (
        patch("citadel.tasks.project_tasks.acquire_task_lock", return_value=True),
        patch("citadel.tasks.project_tasks.release_task_lock"),
        patch("citadel.tasks.project_tasks.is_task_locked", return_value=False),
        patch("asyncio.create_subprocess_exec", return_value=mock_proc),
        patch(
            "citadel.tasks.project_tasks.sync_project_integration_task.delay",
            side_effect=lambda p, k: dispatched_keys.append(k),
        ),
    ):
        await _sync_project_integrations_task(pid)

        # Orchestrator dispatches subtasks sequentially starting with argocd_project
        assert dispatched_keys == ["argocd_project"]

        mid_state = client.get(f"/api/v1/projects/{pid}/_state").json()["sync_state"]
        assert mid_state["status"] == "in_progress"
        assert mid_state["completed"] == 1
        assert mid_state["tasks"]["namespace"]["status"] == "completed"

        idx = 0
        while idx < len(dispatched_keys):
            await _sync_project_integration_task(pid, dispatched_keys[idx])
            idx += 1

        assert dispatched_keys == [
            "argocd_project",
            "trusted_certs",
            "self_signed_issuer",
            "container_registries",
            "envoy_gateway",
            "wildcard_certificate",
            "citadel_project_integrations",
        ]

    final_state = client.get(f"/api/v1/projects/{pid}/_state").json()["sync_state"]
    assert final_state["status"] == "completed"
    assert final_state["completed"] == 8
    for key in ("namespace", *dispatched_keys):
        assert final_state["tasks"][key]["status"] == "completed"
        assert "configured" in (final_state["tasks"][key]["logs"] or "")


@pytest.mark.asyncio
async def test_project_state_envoy_gateway_stale_on_hostname_mismatch(client: TestClient):
    """Project _state marks envoy_gateway as stale when Gateway listener hostname mismatches ingress_domain."""
    cluster, project = _make_project_and_cluster_sync(
        client, "gwstale", ingress_domain="225.home.kagesenshi.org"
    )

    engine = get_engine()
    async with AsyncSession(engine) as session:
        status_row = K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online")
        session.add(status_row)
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs"))]
    )

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "appprojects":
            return {"metadata": {"name": name}}
        if plural == "issuers":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        if plural == "gateways":
            return {
                "spec": {
                    "listeners": [
                        {"name": "wildcard-https", "hostname": "*.224.home.kagesenshi.org"}
                    ]
                },
                "status": {"conditions": [{"type": "Programmed", "status": "True"}]},
            }
        if plural == "certificates":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    gw_status = resp.json()["integrations_status"]["envoy_gateway"]
    assert gw_status["status"] == "stale"
    assert "*.224.home.kagesenshi.org" in gw_status["message"]
    assert "*.225.home.kagesenshi.org" in gw_status["message"]


@pytest.mark.asyncio
async def test_project_state_envoy_gateway_online_when_hostname_matches(client: TestClient):
    """Project _state reports envoy_gateway as online when Gateway listener hostname matches ingress_domain."""
    cluster, project = _make_project_and_cluster_sync(
        client, "gwmatch", ingress_domain="225.home.kagesenshi.org"
    )

    engine = get_engine()
    async with AsyncSession(engine) as session:
        status_row = K8sClusterStatus(k8s_cluster_id=cluster["id"], status="online")
        session.add(status_row)
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs"))]
    )

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "appprojects":
            return {"metadata": {"name": name}}
        if plural == "issuers":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        if plural == "gateways":
            return {
                "spec": {
                    "listeners": [
                        {"name": "wildcard-https", "hostname": "*.225.home.kagesenshi.org"}
                    ]
                },
                "status": {"conditions": [{"type": "Programmed", "status": "True"}]},
            }
        if plural == "certificates":
            return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    gw_status = resp.json()["integrations_status"]["envoy_gateway"]
    assert gw_status["status"] == "online"


def test_project_state_checks_citadel_project_integrations_without_ingress_domain(
    client: TestClient,
):
    """Verify citadel_project_integrations status is checked even when ingress_domain is None."""
    _, project = _make_project_and_cluster_sync(client, "noing")

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "applications" and name.endswith("-citadel-project-integrations"):
            return {
                "status": {
                    "sync": {"status": "Synced"},
                    "health": {"status": "Healthy"},
                }
            }
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    integrations = resp.json()["integrations_status"]
    assert integrations["citadel_project_integrations"]["status"] == "online"


@pytest.mark.asyncio
async def test_render_citadel_project_integrations_manifest(client: TestClient):
    """Verify SyncProjectIntegrationsAction renders the citadel-project-integrations ArgoCD Application."""
    from citadel.service.project.actions import SyncProjectIntegrationsAction

    _, project_data = _make_project_and_cluster_sync(client, "rendaux")
    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])
        mock_svc = MagicMock()
        mock_svc.session = session
        action = SyncProjectIntegrationsAction(project, mock_svc)
        action.session = session
        manifest, skip_msg = await action._render_integration_manifest(
            "citadel_project_integrations"
        )

    assert skip_msg is None
    assert "kind: Application" in manifest
    assert "chart: citadel-project-integrations" in manifest
    assert "citadel-probe" in manifest
    assert "auth:" in manifest
    assert "token:" in manifest

    # Verify probe_token was persisted on Project and is redacted in API responses
    async with AsyncSession(engine, expire_on_commit=False) as session:
        refreshed = await session.get(Project, project_data["id"])
        assert refreshed is not None
        assert refreshed.probe_token

    get_resp = client.get(f"/api/v1/projects/{project_data['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json().get("probe_token") in (None, "__REDACTED__")


def test_project_state_detects_citadel_project_integrations_drift(
    client: TestClient,
):
    """Verify citadel_project_integrations is marked outdated when live spec.source differs from expected."""
    _, project = _make_project_and_cluster_sync(client, "drift")

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "applications" and name.endswith("-citadel-project-integrations"):
            return {
                "spec": {
                    "source": {
                        "repoURL": "ghcr.io/dataxera/citadel/charts",
                        "chart": "citadel-project-integrations",
                        "targetRevision": "0.0.1",
                        "helm": {"values": "serviceMonitor:\n  enabled: false\n"},
                    }
                },
                "status": {
                    "sync": {"status": "Synced"},
                    "health": {"status": "Healthy"},
                },
            }
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    info = resp.json()["integrations_status"]["citadel_project_integrations"]
    assert info["status"] == "outdated"
    assert info["drifted"] is True
    assert info["version"] == "0.0.1"
    assert "outdated" in info["message"].lower()


@pytest.mark.asyncio
async def test_project_state_no_drift_when_citadel_project_integrations_matches(
    client: TestClient,
):
    """Verify citadel_project_integrations stays online with drifted=False when spec.source matches."""
    import yaml
    from citadel.service.project.k8s import render_project_integration_manifest

    _, project_data = _make_project_and_cluster_sync(client, "nodrift")

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])
        manifest, _ = await render_project_integration_manifest(
            session, project, "citadel_project_integrations"
        )
    expected_source = yaml.safe_load(manifest)["spec"]["source"]

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "applications" and name.endswith("-citadel-project-integrations"):
            return {
                "spec": {"source": expected_source},
                "status": {
                    "sync": {"status": "Synced"},
                    "health": {"status": "Healthy"},
                },
            }
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project_data['id']}/_state")

    assert resp.status_code == 200
    info = resp.json()["integrations_status"]["citadel_project_integrations"]
    assert info["status"] == "online"
    assert info["drifted"] is False
    assert info["version"] == expected_source["targetRevision"]


def test_project_state_citadel_project_integrations_prefers_sync_revision(
    client: TestClient,
):
    """Verify citadel_project_integrations reports status.sync.revision as version when present."""
    _, project = _make_project_and_cluster_sync(client, "syncrev")

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(
        status=SimpleNamespace(phase="Active")
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])

    def _get_custom_object(group, version, namespace, plural, name):
        if plural == "applications" and name.endswith("-citadel-project-integrations"):
            return {
                "spec": {
                    "source": {
                        "repoURL": "ghcr.io/dataxera/citadel/charts",
                        "chart": "citadel-project-integrations",
                        "targetRevision": "0.1.0",
                    }
                },
                "status": {
                    "sync": {"status": "Synced", "revision": "0.2.0"},
                    "health": {"status": "Healthy"},
                },
            }
        raise ApiException(status=404)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{project['id']}/_state")

    assert resp.status_code == 200
    info = resp.json()["integrations_status"]["citadel_project_integrations"]
    assert info["version"] == "0.2.0"


@pytest.mark.asyncio
async def test_project_sync_skips_citadel_project_integrations_when_up_to_date(
    client: TestClient,
):
    """Sync skips kubectl apply for citadel_project_integrations when live ArgoCD Application matches stack."""
    import yaml
    from unittest.mock import AsyncMock
    from citadel.service.project.actions import SyncProjectIntegrationsAction
    from citadel.service.project.k8s import render_project_integration_manifest
    from citadel.service.project.service import ProjectService

    _, project_data = _make_project_and_cluster_sync(client, "skipok")

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])
        manifest, _ = await render_project_integration_manifest(
            session, project, "citadel_project_integrations"
        )
        expected_source = yaml.safe_load(manifest)["spec"]["source"]

        mock_custom_api = MagicMock()
        mock_custom_api.get_namespaced_custom_object.return_value = {
            "spec": {"source": expected_source},
        }

        svc = ProjectService(MagicMock(headers={}), session)
        action = SyncProjectIntegrationsAction(project, svc)
        action.session = session

        with (
            patch("kubernetes.config.load_incluster_config"),
            patch("kubernetes.client.ApiClient"),
            patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
            patch(
                "citadel.service.project.actions.apply_manifest_to_cluster",
                new_callable=AsyncMock,
            ) as mock_apply,
        ):
            msg = await action.run_integration("citadel_project_integrations")

        mock_apply.assert_not_awaited()
        assert msg == "Already installed"


@pytest.mark.asyncio
async def test_project_sync_upgrades_citadel_project_integrations_when_drifted(
    client: TestClient,
):
    """Sync applies updated manifest for citadel_project_integrations when live ArgoCD Application version differs."""
    from unittest.mock import AsyncMock
    from citadel.service.project.actions import SyncProjectIntegrationsAction
    from citadel.service.project.service import ProjectService

    _, project_data = _make_project_and_cluster_sync(client, "upgrdrift")

    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        project = await session.get(Project, project_data["id"])

        mock_custom_api = MagicMock()
        mock_custom_api.get_namespaced_custom_object.return_value = {
            "spec": {
                "source": {
                    "repoURL": "ghcr.io/dataxera/citadel/charts",
                    "chart": "citadel-project-integrations",
                    "targetRevision": "0.0.1",
                }
            },
        }

        svc = ProjectService(MagicMock(headers={}), session)
        action = SyncProjectIntegrationsAction(project, svc)
        action.session = session

        with (
            patch("kubernetes.config.load_incluster_config"),
            patch("kubernetes.client.ApiClient"),
            patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
            patch(
                "citadel.service.project.actions.apply_manifest_to_cluster",
                new_callable=AsyncMock,
            ) as mock_apply,
        ):
            msg = await action.run_integration("citadel_project_integrations")

        mock_apply.assert_awaited_once()
        assert msg is None


