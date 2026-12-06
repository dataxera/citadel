# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.crypto import encrypt_password
from citadel.fw.model import get_engine
from citadel.service.container_registry.model import ContainerRegistry
from citadel.service.k8s_cluster.model import K8sClusterStatus
from citadel.service.project.actions import (
    PROJECT_INTEGRATIONS,
    SyncProjectIntegrationsAction,
)
from citadel.service.project.model import Project
from citadel.service.project.service import ProjectService


def _create_registry(client: TestClient, name: str, url: str, username: str, password: str) -> dict:
    """Helper to create a global container registry via API."""
    resp = client.post(
        "/api/v1/container_registries",
        json={
            "name": name,
            "title": name.replace("-", " ").title(),
            "url": url,
            "username": username,
            "password": password,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_project_select_multiple_container_registries(client: TestClient, test_cluster: dict):
    """Project can select one or many global container registries and update them."""
    reg1 = _create_registry(client, "reg-ghcr", "https://ghcr.io", "user1", "pass1")
    reg2 = _create_registry(client, "reg-docker", "https://index.docker.io/v1/", "user2", "pass2")

    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-multi-reg",
            "title": "Project Multi Reg",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "reg1.example.com",
            "container_registry_ids": [reg1["id"], reg2["id"]],
        },
    )
    assert resp.status_code == 200, resp.text
    project = resp.json()["data"]
    assert project["container_registry_ids"] == [reg1["id"], reg2["id"]]

    # Update to select only one registry
    update_resp = client.put(
        f"/api/v1/projects/{project['id']}",
        json={
            "name": "proj-multi-reg",
            "title": "Project Multi Reg",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "reg1.example.com",
            "container_registry_ids": [reg2["id"]],
        },
    )
    assert update_resp.status_code == 200, update_resp.text
    assert update_resp.json()["data"]["container_registry_ids"] == [reg2["id"]]


def test_project_rejects_invalid_container_registry_id(client: TestClient, test_cluster: dict):
    """Creating or updating a project with a non-existent container registry ID fails with 422."""
    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-bad-reg",
            "title": "Project Bad Reg",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "reg2.example.com",
            "container_registry_ids": [999999],
        },
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_sync_renders_container_registries_secret(client: TestClient, test_cluster: dict):
    """SyncProjectIntegrationsAction renders a kubernetes.io/dockerconfigjson Secret for selected registries."""
    reg1 = _create_registry(client, "sync-ghcr", "https://ghcr.io", "alice", "s3cr3t1")
    reg2 = _create_registry(client, "sync-quay", "quay.io", "bob", "s3cr3t2")

    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-sync-reg",
            "title": "Proj Sync Reg",
            "k8s_cluster_id": test_cluster["id"],
            "k8s_namespace": "proj-sync-ns",
            "ingress_domain": "reg3.example.com",
            "container_registry_ids": [reg1["id"], reg2["id"]],
        },
    )
    assert p_resp.status_code == 200, p_resp.text
    proj_id = p_resp.json()["data"]["id"]

    assert ("container_registries", "Container Registries") in PROJECT_INTEGRATIONS

    engine = get_engine()
    async with AsyncSession(engine) as session:
        project = await session.get(Project, proj_id)
        svc = ProjectService(MagicMock(), session)
        action = SyncProjectIntegrationsAction(project, svc)
        manifest, skip_msg = await action._render_integration_manifest("container_registries")

    assert skip_msg is None
    secret = yaml.safe_load(manifest)
    assert secret["apiVersion"] == "v1"
    assert secret["kind"] == "Secret"
    assert secret["metadata"]["name"] == "container-registries"
    assert secret["metadata"]["namespace"] == "proj-sync-ns"
    assert secret["type"] == "kubernetes.io/dockerconfigjson"

    decoded = json.loads(base64.b64decode(secret["data"][".dockerconfigjson"]).decode("utf-8"))
    assert "auths" in decoded
    assert decoded["auths"]["https://ghcr.io"]["username"] == "alice"
    assert decoded["auths"]["https://ghcr.io"]["password"] == "s3cr3t1"
    assert decoded["auths"]["https://ghcr.io"]["auth"] == base64.b64encode(b"alice:s3cr3t1").decode("utf-8")
    assert decoded["auths"]["quay.io"]["username"] == "bob"
    assert decoded["auths"]["quay.io"]["password"] == "s3cr3t2"
    assert decoded["auths"]["quay.io"]["auth"] == base64.b64encode(b"bob:s3cr3t2").decode("utf-8")


@pytest.mark.asyncio
async def test_sync_renders_empty_container_registries_secret(client: TestClient, test_cluster: dict):
    """When no container registries are selected, secret still renders valid empty auths JSON."""
    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-empty-reg",
            "title": "Proj Empty Reg",
            "k8s_cluster_id": test_cluster["id"],
            "k8s_namespace": "proj-empty-ns",
            "ingress_domain": "reg4.example.com",
        },
    )
    assert p_resp.status_code == 200, p_resp.text
    proj_id = p_resp.json()["data"]["id"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        project = await session.get(Project, proj_id)
        svc = ProjectService(MagicMock(), session)
        action = SyncProjectIntegrationsAction(project, svc)
        manifest, skip_msg = await action._render_integration_manifest("container_registries")

    assert skip_msg is None
    secret = yaml.safe_load(manifest)
    assert secret["type"] == "kubernetes.io/dockerconfigjson"
    decoded = json.loads(base64.b64decode(secret["data"][".dockerconfigjson"]).decode("utf-8"))
    assert decoded == {"auths": {}}


@pytest.mark.asyncio
async def test_project_state_reports_container_registries_status(client: TestClient):
    """Project _state reports container_registries online when secret exists and offline when missing."""
    c_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "reg-state-cluster",
            "title": "Reg State Cluster",
            "type": "in-cluster",
        },
    )
    assert c_resp.status_code == 200, c_resp.text
    cluster_id = c_resp.json()["data"]["id"]

    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-state-reg",
            "title": "Proj State Reg",
            "k8s_cluster_id": cluster_id,
            "k8s_namespace": "proj-state-reg",
            "ingress_domain": "reg5.example.com",
        },
    )
    assert p_resp.status_code == 200, p_resp.text
    proj_id = p_resp.json()["data"]["id"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(K8sClusterStatus(k8s_cluster_id=cluster_id, status="online"))
        await session.commit()

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespace.return_value = SimpleNamespace(status=SimpleNamespace(phase="Active"))
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(metadata=SimpleNamespace(name="trusted-certs")),
            SimpleNamespace(metadata=SimpleNamespace(name="container-registries")),
        ]
    )
    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {"conditions": [{"type": "Ready", "status": "True"}]}
    }

    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp = client.get(f"/api/v1/projects/{proj_id}/_state")

    assert resp.status_code == 200
    assert resp.json()["integrations_status"]["container_registries"]["status"] == "online"

    # Now test when secret is absent
    mock_core_v1.list_namespaced_secret.return_value = SimpleNamespace(items=[])
    with (
        patch("kubernetes.config.load_incluster_config"),
        patch("kubernetes.client.ApiClient"),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        resp_offline = client.get(f"/api/v1/projects/{proj_id}/_state")

    assert resp_offline.status_code == 200
    assert resp_offline.json()["integrations_status"]["container_registries"]["status"] == "offline"
