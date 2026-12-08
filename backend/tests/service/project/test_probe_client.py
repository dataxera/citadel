# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.project.probe_client import (
    ProbeClientError,
    get_probe_status,
    probe_db,
    probe_http,
    probe_ldap,
    probe_s3,
    probe_smtp,
    probe_tcp,
)


def _make_cluster() -> K8sCluster:
    return K8sCluster(
        id=1,
        name="test-cluster",
        title="Test Cluster",
        type=K8sClusterType.REMOTE,
        kubeconfig="apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\nusers: []\n",
    )


def _mock_k8s_client(response_payload: dict, token: str = "secret-token"):
    """Build mocked kubernetes ApiClient and CoreV1Api for proxy & secret calls."""
    mock_api_client = MagicMock()
    mock_api_client.call_api.return_value = json.dumps(response_payload)

    mock_secret = SimpleNamespace(
        data={"token": base64.b64encode(token.encode("utf-8")).decode("utf-8")}
    )
    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespaced_secret.return_value = mock_secret
    return mock_api_client, mock_core_v1


@pytest.mark.asyncio
async def test_probe_smtp_proxies_through_k8s_api():
    """Verify probe_smtp calls the K8s service proxy with Bearer token and returns parsed JSON."""
    cluster = _make_cluster()
    expected = {"status": "success", "message": "SMTP ok", "latency_ms": 12}
    mock_api_client, mock_core_v1 = _mock_k8s_client(expected)

    with (
        patch(
            "citadel.service.project.probe_client._build_k8s_client",
            return_value=(mock_api_client, mock_core_v1),
        ),
    ):
        result = await probe_smtp(
            cluster,
            "proj-ns",
            {"host": "smtp.internal", "port": 587, "encryption": "starttls"},
        )

    assert result == expected
    mock_core_v1.read_namespaced_secret.assert_called_once_with(
        name="citadel-probe-token", namespace="proj-ns"
    )
    call_args, call_kwargs = mock_api_client.call_api.call_args
    assert call_args[0] == "/api/v1/namespaces/proj-ns/services/citadel-probe:8080/proxy/api/v1/probe/smtp"
    assert call_args[1] == "POST"
    assert "Authorization" not in call_kwargs["header_params"]
    assert call_kwargs["header_params"]["X-Probe-Token"] == "secret-token"
    assert call_kwargs["auth_settings"] == ["BearerToken"]
    assert call_kwargs["response_type"] == "object"


@pytest.mark.asyncio
async def test_probe_uses_explicit_token_without_reading_secret():
    """Verify passing an explicit token skips reading citadel-probe-token Secret."""
    cluster = _make_cluster()
    expected = {"status": "success", "message": "HTTP ok", "latency_ms": 8}
    mock_api_client, mock_core_v1 = _mock_k8s_client(expected)

    with patch(
        "citadel.service.project.probe_client._build_k8s_client",
        return_value=(mock_api_client, mock_core_v1),
    ):
        result = await probe_http(
            cluster,
            "proj-ns",
            {"url": "https://s3.internal"},
            token="explicit-token",
        )

    assert result == expected
    mock_core_v1.read_namespaced_secret.assert_not_called()
    _, call_kwargs = mock_api_client.call_api.call_args
    assert call_kwargs["header_params"]["X-Probe-Token"] == "explicit-token"
    assert "Authorization" not in call_kwargs["header_params"]
    assert call_kwargs["auth_settings"] == ["BearerToken"]


@pytest.mark.asyncio
async def test_probe_ldap_and_tcp_and_http_paths():
    """Verify probe_ldap, probe_tcp, and probe_http target the expected proxy endpoints."""
    cluster = _make_cluster()
    expected = {"status": "success", "message": "ok", "latency_ms": 5}
    mock_api_client, mock_core_v1 = _mock_k8s_client(expected)

    with patch(
        "citadel.service.project.probe_client._build_k8s_client",
        return_value=(mock_api_client, mock_core_v1),
    ):
        await probe_ldap(cluster, "ns1", {"server_url": "ldaps://ldap.internal"})
        assert mock_api_client.call_api.call_args[0][0].endswith("/proxy/api/v1/probe/ldap")

        await probe_tcp(cluster, "ns1", {"host": "db.internal", "port": 5432})
        assert mock_api_client.call_api.call_args[0][0].endswith("/proxy/api/v1/probe/tcp")

        await probe_http(cluster, "ns1", {"url": "https://minio.internal/minio/health/live"})
        assert mock_api_client.call_api.call_args[0][0].endswith("/proxy/api/v1/probe/http")

        await probe_s3(cluster, "ns1", {"region": "us-east-1", "access_key": "ak", "secret_key": "sk"})
        assert mock_api_client.call_api.call_args[0][0].endswith("/proxy/api/v1/probe/s3")

        await probe_db(cluster, "ns1", {"engine": "postgresql", "host": "db.internal", "port": 5432})
        assert mock_api_client.call_api.call_args[0][0].endswith("/proxy/api/v1/probe/db")


@pytest.mark.asyncio
async def test_get_probe_status_uses_get():
    """Verify get_probe_status performs a GET against /api/v1/status."""
    cluster = _make_cluster()
    expected = {"status": "ok", "summary": {"total": 1, "online": 1, "degraded": 0, "offline": 0}, "targets": {}}
    mock_api_client, mock_core_v1 = _mock_k8s_client(expected)

    with patch(
        "citadel.service.project.probe_client._build_k8s_client",
        return_value=(mock_api_client, mock_core_v1),
    ):
        res = await get_probe_status(cluster, "proj-ns")

    assert res == expected
    call_args, _ = mock_api_client.call_api.call_args
    assert call_args[0] == "/api/v1/namespaces/proj-ns/services/citadel-probe:8080/proxy/api/v1/status"
    assert call_args[1] == "GET"


@pytest.mark.asyncio
async def test_probe_client_raises_on_proxy_failure():
    """Verify ProbeClientError is raised when the K8s API proxy call fails."""
    cluster = _make_cluster()
    mock_api_client, mock_core_v1 = _mock_k8s_client({})
    mock_api_client.call_api.side_effect = RuntimeError("503 Service Unavailable")

    with patch(
        "citadel.service.project.probe_client._build_k8s_client",
        return_value=(mock_api_client, mock_core_v1),
    ):
        with pytest.raises(ProbeClientError, match="503 Service Unavailable"):
            await probe_smtp(cluster, "proj-ns", {"host": "smtp.internal"})
