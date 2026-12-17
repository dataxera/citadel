# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml

from citadel.platform_service.superset.service import SupersetPlatformService


@pytest.mark.asyncio
async def test_platform_poll_status_marks_outdated_on_argo_drift():
    """poll_status should mark an online platform service as outdated when ArgoCD spec.source drifted."""
    expected_manifest = """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-svc
  namespace: argocd
spec:
  source:
    repoURL: https://charts.example.com
    chart: my-chart
    targetRevision: "2.0.0"
    helm:
      values: |
        replicaCount: 2
"""
    session = MagicMock()
    session.flush = AsyncMock()
    model = SimpleNamespace(id=1, name="my-svc")
    state = SimpleNamespace(
        active=True,
        status="online",
        message="Sync: Synced, Health: Healthy",
        last_heartbeat=None,
        extra_data={},
    )

    svc = SupersetPlatformService(MagicMock(headers={}), session)

    class _MockPoller:
        def __init__(self, service, mdl):
            pass

        async def poll(self):
            state.status = "online"
            state.message = "Sync: Synced, Health: Healthy"

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "my-svc"},
        "spec": {
            "source": {
                "repoURL": "https://charts.example.com",
                "chart": "my-chart",
                "targetRevision": "1.0.0",
                "helm": {"values": "replicaCount: 1\n"},
            }
        },
    }

    with (
        patch.object(svc, "_poller_class", _MockPoller),
        patch.object(svc, "platform_state", AsyncMock(return_value=state)),
        patch.object(svc, "project", AsyncMock(return_value=None)),
        patch.object(svc, "kubeconfig", AsyncMock(return_value=None)),
        patch.object(svc, "render_manifests", AsyncMock(return_value=expected_manifest)),
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        await svc.poll_status(model)

    assert state.status == "outdated"
    assert "Config outdated" in state.message
    drift_details = state.extra_data.get("drift_details")
    assert isinstance(drift_details, list) and len(drift_details) == 1
    assert drift_details[0]["app_name"] == "my-svc"
    changed_paths = {c["path"]: c for c in drift_details[0]["changes"]}
    assert changed_paths["targetRevision"]["live"] == "1.0.0"
    assert changed_paths["targetRevision"]["expected"] == "2.0.0"
    assert changed_paths["values.replicaCount"]["live"] == 1
    assert changed_paths["values.replicaCount"]["expected"] == 2


@pytest.mark.asyncio
async def test_platform_poll_status_stays_online_when_argo_source_matches():
    """poll_status should keep online status when live ArgoCD spec.source matches rendered manifest."""
    expected_manifest = """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-svc
  namespace: argocd
spec:
  source:
    repoURL: https://charts.example.com
    chart: my-chart
    targetRevision: "2.0.0"
    helm:
      values: |
        replicaCount: 2
"""
    parsed_source = yaml.safe_load(expected_manifest)["spec"]["source"]
    session = MagicMock()
    session.flush = AsyncMock()
    model = SimpleNamespace(id=1, name="my-svc")
    state = SimpleNamespace(
        active=True,
        status="online",
        message="Sync: Synced, Health: Healthy",
        last_heartbeat=None,
        extra_data={"drift_details": [{"app_name": "my-svc", "changes": [{"path": "targetRevision"}]}]},
    )

    svc = SupersetPlatformService(MagicMock(headers={}), session)

    class _MockPoller:
        def __init__(self, service, mdl):
            pass

        async def poll(self):
            state.status = "online"
            state.message = "Sync: Synced, Health: Healthy"

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "my-svc"},
        "spec": {"source": parsed_source},
    }

    with (
        patch.object(svc, "_poller_class", _MockPoller),
        patch.object(svc, "platform_state", AsyncMock(return_value=state)),
        patch.object(svc, "project", AsyncMock(return_value=None)),
        patch.object(svc, "kubeconfig", AsyncMock(return_value=None)),
        patch.object(svc, "render_manifests", AsyncMock(return_value=expected_manifest)),
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom_api),
    ):
        await svc.poll_status(model)

    assert state.status == "online"
    assert state.message == "Sync: Synced, Health: Healthy"
    assert "drift_details" not in state.extra_data
