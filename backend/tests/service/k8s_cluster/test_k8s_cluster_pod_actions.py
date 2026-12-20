# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from kubernetes.client.rest import ApiException

from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.k8s_cluster.pod_exec import (
    _memory_tickets,
    consume_exec_ticket,
    create_exec_ticket,
    normalize_exec_shell,
)
from citadel.service.k8s_cluster.service import K8sClusterService, extract_pod_info
from citadel.service.k8s_cluster.views import (
    PodExecTicketRequest,
    create_pod_exec_ticket_view,
    delete_pod_view,
    pod_exec_websocket_view,
    stream_pod_logs_view,
)


def _make_cluster(cluster_id: int = 1) -> K8sCluster:
    """Create a minimal K8sCluster instance for unit testing."""
    return K8sCluster(
        id=cluster_id,
        name="prod-cluster",
        type=K8sClusterType.IN_CLUSTER,
    )


def test_extract_pod_info_includes_containers_and_init_containers():
    """Verify extract_pod_info returns both container and init container names."""
    pod = SimpleNamespace(
        metadata=SimpleNamespace(
            name="web-0",
            namespace="apps",
            creation_timestamp=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
            deletion_timestamp=None,
        ),
        spec=SimpleNamespace(
            node_name="worker-1",
            containers=[
                SimpleNamespace(name="app", resources=None),
                SimpleNamespace(name="sidecar", resources=None),
            ],
            init_containers=[SimpleNamespace(name="init-db")],
        ),
        status=SimpleNamespace(phase="Running", pod_ip="10.0.0.5", container_statuses=[]),
    )
    info = extract_pod_info(pod)
    assert info["containers"] == ["app", "sidecar"]
    assert info["init_containers"] == ["init-db"]


def test_normalize_exec_shell_accepts_allowed_and_rejects_invalid():
    """Verify shell normalization returns expected commands and rejects invalid shells."""
    assert normalize_exec_shell("/bin/bash") == ["/bin/bash"]
    assert normalize_exec_shell("/bin/sh") == ["/bin/sh"]
    auto_cmd = normalize_exec_shell("auto")
    assert auto_cmd[0] == "/bin/sh"
    assert "bash" in auto_cmd[2]
    with pytest.raises(ValueError):
        normalize_exec_shell("/bin/evil")


@pytest.mark.asyncio
async def test_exec_ticket_is_single_use_and_checks_target():
    """Verify exec tickets cannot be reused or used against a different pod."""
    _memory_tickets.clear()
    with patch("citadel.service.k8s_cluster.pod_exec._get_redis_client", return_value=None):
        issued = await create_exec_ticket(
            cluster_id=7,
            namespace="apps",
            pod_name="web-0",
            container="app",
            shell="/bin/sh",
            user_id=42,
        )
        assert issued["expires_in"] == 30
        ticket = issued["ticket"]

        # Mismatched pod consumes/rejects ticket safely
        assert (
            await consume_exec_ticket(
                ticket, cluster_id=7, namespace="apps", pod_name="other-pod"
            )
            is None
        )

        # Fresh ticket succeeds once then fails on replay
        issued2 = await create_exec_ticket(
            cluster_id=7,
            namespace="apps",
            pod_name="web-0",
            container="app",
            shell="/bin/bash",
            user_id=42,
        )
        payload = await consume_exec_ticket(
            issued2["ticket"], cluster_id=7, namespace="apps", pod_name="web-0"
        )
        assert payload is not None
        assert payload["container"] == "app"
        assert payload["shell"] == "/bin/bash"
        assert payload["user_id"] == 42

        assert (
            await consume_exec_ticket(
                issued2["ticket"], cluster_id=7, namespace="apps", pod_name="web-0"
            )
            is None
        )


@pytest.mark.asyncio
async def test_delete_pod_delegates_and_handles_errors():
    """Verify delete_pod calls Kubernetes API and delete_pod_view maps ApiException."""
    cluster = _make_cluster()
    svc = K8sClusterService(request=MagicMock(), session=MagicMock())
    core_v1 = MagicMock()

    with patch.object(svc, "_get_core_v1_client", return_value=core_v1):
        result = await svc.delete_pod(cluster, "apps", "web-0")

    core_v1.delete_namespaced_pod.assert_called_once_with(name="web-0", namespace="apps")
    assert result == {"status": "deleted", "namespace": "apps", "name": "web-0"}

    mock_svc = MagicMock(spec=K8sClusterService)
    mock_svc.get = AsyncMock(return_value=cluster)
    mock_svc.delete_pod = AsyncMock(side_effect=ApiException(status=404, reason="Not Found"))
    with pytest.raises(HTTPException) as exc_info:
        await delete_pod_view(
            id=1,
            namespace="apps",
            pod_name="missing",
            svc=mock_svc,
            user=SimpleNamespace(id=1),
            session=MagicMock(),
        )
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_stream_pod_logs_yields_utf8_chunks():
    """Verify stream_pod_logs streams decoded UTF-8 chunks and bounds tail_lines."""
    cluster = _make_cluster()
    svc = K8sClusterService(request=MagicMock(), session=MagicMock())
    core_v1 = MagicMock()
    fake_resp = MagicMock()
    fake_resp.stream.return_value = iter([b"line 1\n", b"line 2\n"])
    core_v1.read_namespaced_pod_log.return_value = fake_resp

    with patch.object(svc, "_get_core_v1_client", return_value=core_v1):
        chunks = [
            chunk
            async for chunk in svc.stream_pod_logs(
                cluster,
                "apps",
                "web-0",
                container="app",
                tail_lines=99999,
                follow=False,
                timestamps=True,
            )
        ]

    assert "".join(chunks) == "line 1\nline 2\n"
    core_v1.read_namespaced_pod_log.assert_called_once_with(
        name="web-0",
        namespace="apps",
        container="app",
        follow=False,
        tail_lines=5000,
        timestamps=True,
        _preload_content=False,
        _request_timeout=30,
    )


@pytest.mark.asyncio
async def test_stream_pod_logs_view_returns_streaming_response():
    """Verify stream_pod_logs_view opens stream eagerly and disables buffering headers."""
    cluster = _make_cluster()
    mock_svc = MagicMock(spec=K8sClusterService)
    mock_svc.get = AsyncMock(return_value=cluster)
    mock_svc.open_pod_log_stream = AsyncMock(return_value=MagicMock())

    async def _gen(_resp, **_kwargs):
        yield "hello\n"

    mock_svc.iter_pod_log_stream = MagicMock(side_effect=_gen)

    resp = await stream_pod_logs_view(
        id=1,
        namespace="apps",
        pod_name="web-0",
        request=MagicMock(is_disconnected=AsyncMock(return_value=False)),
        container="app",
        tail_lines=100,
        follow=True,
        timestamps=False,
        svc=mock_svc,
        user=SimpleNamespace(id=1),
        session=AsyncMock(),
    )
    assert resp.headers.get("X-Accel-Buffering") == "no"
    assert resp.headers.get("Cache-Control") == "no-cache"


@pytest.mark.asyncio
async def test_stream_pod_logs_view_returns_http_error_before_streaming():
    """Verify ApiException when opening log stream returns proper HTTP status instead of 200 0B."""
    cluster = _make_cluster()
    mock_svc = MagicMock(spec=K8sClusterService)
    mock_svc.get = AsyncMock(return_value=cluster)
    mock_svc.open_pod_log_stream = AsyncMock(
        side_effect=ApiException(status=404, reason="Not Found")
    )

    with pytest.raises(HTTPException) as exc_info:
        await stream_pod_logs_view(
            id=1,
            namespace="apps",
            pod_name="missing",
            request=MagicMock(is_disconnected=AsyncMock(return_value=False)),
            container="app",
            tail_lines=100,
            follow=True,
            timestamps=False,
            svc=mock_svc,
            user=SimpleNamespace(id=1),
            session=MagicMock(),
        )
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_iter_pod_log_stream_exits_when_client_disconnects():
    """Verify iter_pod_log_stream stops and closes response when client disconnects."""
    gate = threading.Event()
    fake_resp = MagicMock()

    def _blocking_stream(amt=4096, decode_content=True):
        gate.wait(timeout=2)
        return iter([])

    fake_resp.stream.side_effect = _blocking_stream
    fake_resp.close.side_effect = gate.set

    is_disconnected = AsyncMock(return_value=True)
    chunks = [
        c
        async for c in K8sClusterService.iter_pod_log_stream(
            fake_resp,
            is_disconnected=is_disconnected,
            disconnect_check_interval=0.05,
        )
    ]
    assert chunks == []
    fake_resp.close.assert_called()


@pytest.mark.asyncio
async def test_create_exec_ticket_view_and_invalid_ws_ticket():
    """Verify ticket view rejects bad shell and WebSocket rejects invalid tickets."""
    cluster = _make_cluster()
    mock_svc = MagicMock(spec=K8sClusterService)
    mock_svc.get = AsyncMock(return_value=cluster)

    with patch("citadel.service.k8s_cluster.pod_exec._get_redis_client", return_value=None):
        res = await create_pod_exec_ticket_view(
            id=1,
            namespace="apps",
            pod_name="web-0",
            payload=PodExecTicketRequest(container="app", shell="/bin/sh"),
            svc=mock_svc,
            user=SimpleNamespace(id=9),
            session=MagicMock(),
        )
        assert "ticket" in res
        assert res["expires_in"] == 30

        with pytest.raises(HTTPException) as exc_info:
            await create_pod_exec_ticket_view(
                id=1,
                namespace="apps",
                pod_name="web-0",
                payload=PodExecTicketRequest(container="app", shell="/bin/zsh"),
                svc=mock_svc,
                user=SimpleNamespace(id=9),
                session=MagicMock(),
            )
        assert exc_info.value.status_code == 400

    ws = AsyncMock()
    with patch("citadel.service.k8s_cluster.pod_exec._get_redis_client", return_value=None):
        await pod_exec_websocket_view(
            websocket=ws,
            id=1,
            namespace="apps",
            pod_name="web-0",
            ticket="bad-ticket",
            session=MagicMock(),
        )
    ws.close.assert_awaited_once_with(code=4401, reason="Invalid or expired exec ticket")
