# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from citadel.platform_service.trino.model import TrinoPlatform
from citadel.platform_service.trino.service import TrinoPlatformService


def _make_trino_service() -> TrinoPlatformService:
    """Create a TrinoPlatformService instance with mocked request and session."""
    return TrinoPlatformService(request=MagicMock(), session=MagicMock())


@pytest.mark.asyncio
async def test_decommission_uses_foreground_propagation_and_deletes_cert_secret():
    """_decommission_from_cluster must use Foreground propagation and delete cert-manager TLS secrets."""
    svc = _make_trino_service()
    manifest = """
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: my-trino-tls
  namespace: proj-ns
spec:
  secretName: my-trino-tls
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-trino
  namespace: argocd
"""
    mock_dynamic = MagicMock()
    cert_res = MagicMock(namespaced=True)
    app_res = MagicMock(namespaced=True)
    secret_res = MagicMock(namespaced=True)

    def _get_res(api_version=None, kind=None):
        if kind == "Certificate":
            return cert_res
        if kind == "Application":
            return app_res
        if kind == "Secret":
            return secret_res
        return MagicMock(namespaced=True)

    mock_dynamic.resources.get.side_effect = _get_res

    with (
        patch("kubernetes.config.new_client_from_config"),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic),
    ):
        await svc._decommission_from_cluster("kubeconfig-yaml", manifest, "proj-ns")

    app_res.patch.assert_called_once()
    app_res.delete.assert_called_once()
    _, app_kwargs = app_res.delete.call_args
    assert app_kwargs["name"] == "my-trino"
    assert app_kwargs["namespace"] == "argocd"
    assert isinstance(app_kwargs["body"], client.V1DeleteOptions)
    assert app_kwargs["body"].propagation_policy == "Foreground"

    cert_res.delete.assert_called_once()
    _, cert_kwargs = cert_res.delete.call_args
    assert cert_kwargs["name"] == "my-trino-tls"
    assert cert_kwargs["namespace"] == "proj-ns"
    assert isinstance(cert_kwargs["body"], client.V1DeleteOptions)
    assert cert_kwargs["body"].propagation_policy == "Foreground"

    secret_res.delete.assert_called_once()
    _, sec_kwargs = secret_res.delete.call_args
    assert sec_kwargs["name"] == "my-trino-tls"
    assert sec_kwargs["namespace"] == "proj-ns"
    assert isinstance(sec_kwargs["body"], client.V1DeleteOptions)
    assert sec_kwargs["body"].propagation_policy == "Foreground"


@pytest.mark.asyncio
async def test_check_decommission_remaining_waits_for_terminating_pods_and_cleans_orphans():
    """When ArgoCD Application is gone (404), keep waiting for terminating pods and delete orphaned resources."""
    svc = _make_trino_service()
    model = TrinoPlatform(id=1, name="my-trino", title="My Trino", project_id=1)
    manifest = """
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: my-trino-tls
  namespace: proj-ns
spec:
  secretName: my-trino-tls
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-trino
  namespace: argocd
"""
    mock_dynamic = MagicMock()
    app_res = MagicMock(namespaced=True)
    app_res.get.side_effect = ApiException(status=404, reason="Not Found")
    cert_res = MagicMock(namespaced=True)
    cert_res.get.side_effect = ApiException(status=404, reason="Not Found")
    secret_res = MagicMock(namespaced=True)
    # TLS Secret still orphaned
    secret_res.get.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino-tls", deletion_timestamp=None)
    )

    def _get_res(api_version=None, kind=None):
        if kind == "Application":
            return app_res
        if kind == "Certificate":
            return cert_res
        if kind == "Secret":
            return secret_res
        return MagicMock(namespaced=True)

    mock_dynamic.resources.get.side_effect = _get_res

    terminating_pod = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino-worker-0", deletion_timestamp="2026-01-01T00:00:00Z")
    )
    orphaned_pod = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino-coordinator-abc", deletion_timestamp=None)
    )
    orphaned_deploy = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino-coordinator", deletion_timestamp=None)
    )

    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = SimpleNamespace(
        items=[terminating_pod, orphaned_pod]
    )
    mock_core_v1.list_namespaced_service.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_config_map.return_value = SimpleNamespace(items=[])
    mock_core_v1.list_namespaced_service_account.return_value = SimpleNamespace(items=[])

    mock_apps_v1 = MagicMock()
    mock_apps_v1.list_namespaced_deployment.return_value = SimpleNamespace(items=[orphaned_deploy])
    mock_apps_v1.list_namespaced_stateful_set.return_value = SimpleNamespace(items=[])
    mock_apps_v1.list_namespaced_replica_set.return_value = SimpleNamespace(items=[])
    mock_apps_v1.list_namespaced_daemon_set.return_value = SimpleNamespace(items=[])

    mock_batch_v1 = MagicMock()
    mock_batch_v1.list_namespaced_job.return_value = SimpleNamespace(items=[])

    mock_policy_v1 = MagicMock()
    mock_policy_v1.list_namespaced_pod_disruption_budget.return_value = SimpleNamespace(items=[])

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.AppsV1Api", return_value=mock_apps_v1),
        patch("kubernetes.client.BatchV1Api", return_value=mock_batch_v1),
        patch("kubernetes.client.PolicyV1Api", return_value=mock_policy_v1),
    ):
        remaining = await svc._check_decommission_remaining(
            model, "kubeconfig-yaml", manifest, "proj-ns"
        )

    # Terminating pod, orphaned pod, orphaned deployment, and orphaned TLS secret are reported
    assert "Pod/my-trino-worker-0" in remaining
    assert "Pod/my-trino-coordinator-abc" in remaining
    assert "Deployment/my-trino-coordinator" in remaining
    assert "Secret/my-trino-tls" in remaining

    # Orphaned (non-terminating) resources were deleted with Foreground propagation
    mock_apps_v1.delete_namespaced_deployment.assert_called_once()
    mock_core_v1.delete_namespaced_pod.assert_called_once_with(
        name="my-trino-coordinator-abc",
        namespace="proj-ns",
        body=client.V1DeleteOptions(propagation_policy="Foreground"),
    )
    secret_res.delete.assert_called_once_with(
        name="my-trino-tls",
        namespace="proj-ns",
        body=client.V1DeleteOptions(propagation_policy="Foreground"),
    )


@pytest.mark.asyncio
async def test_check_decommission_remaining_does_not_delete_children_while_app_exists():
    """While ArgoCD Application still exists, Citadel must not prematurely delete child resources."""
    svc = _make_trino_service()
    model = TrinoPlatform(id=1, name="my-trino", title="My Trino", project_id=1)
    manifest = """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-trino
  namespace: argocd
"""
    mock_dynamic = MagicMock()
    app_res = MagicMock(namespaced=True)
    app_res.get.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino", deletion_timestamp="2026-01-01T00:00:00Z")
    )
    mock_dynamic.resources.get.return_value = app_res

    running_pod = SimpleNamespace(
        metadata=SimpleNamespace(name="my-trino-worker-0", deletion_timestamp=None)
    )
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = SimpleNamespace(items=[running_pod])
    mock_apps_v1 = MagicMock()

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("kubernetes.dynamic.DynamicClient", return_value=mock_dynamic),
        patch("kubernetes.client.CoreV1Api", return_value=mock_core_v1),
        patch("kubernetes.client.AppsV1Api", return_value=mock_apps_v1),
        patch("kubernetes.client.BatchV1Api", return_value=MagicMock()),
        patch("kubernetes.client.PolicyV1Api", return_value=MagicMock()),
    ):
        remaining = await svc._check_decommission_remaining(
            model, "kubeconfig-yaml", manifest, "proj-ns"
        )

    assert "Application/my-trino" in remaining
    assert "Pod/my-trino-worker-0" in remaining
    mock_core_v1.delete_namespaced_pod.assert_not_called()
    mock_apps_v1.delete_namespaced_deployment.assert_not_called()
