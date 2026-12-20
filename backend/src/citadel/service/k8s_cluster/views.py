# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Literal
from fastapi import Depends, HTTPException, Query, Request, WebSocket
from fastapi.responses import StreamingResponse
from kubernetes.client.rest import ApiException
from pydantic import BaseModel, Field
from citadel.fw.auth.model import User
from citadel.fw.auth.service import get_current_user
from citadel.fw.model import AsyncSession
from citadel.fw.permission import require
from .model import K8sCluster
from .pod_exec import (
    authorize_pod_action,
    bridge_pod_exec_websocket,
    consume_exec_ticket,
    create_exec_ticket,
)
from .service import K8sClusterService, VolumeInUseError, _UNSET
from .state import K8sClusterState
from .permission import ConfigureNodes, Delete, Execute, Refresh, Update, View

logger = logging.getLogger(__name__)

# Register state
K8sClusterService.with_state()(K8sClusterState)


class NodeLabelsUpdateRequest(BaseModel):
    """Payload for updating node labels, user-defined roles, and GPU provisioning labels."""

    set_labels: dict[str, str] = Field(default_factory=dict)
    remove_labels: list[str] = Field(default_factory=list)
    roles: list[str] | None = None
    gpu_vendor: Literal["nvidia", "amd", "none"] | None = None


class ClusterTopologyUpdateRequest(BaseModel):
    """Payload for updating cluster rack hierarchy roles, presets, and node assignments."""

    roles: list[str] | None = None
    presets: list[dict[str, str]] | None = None
    assignments: dict[str, dict[str, str | None]] | None = None


@K8sClusterService.model_view("POST", "/_refresh", dependencies=[require(Refresh)])
async def refresh_status_view(
    id: int, svc: K8sClusterService = Depends(K8sClusterService.get_service)
):
    """Manual status refresh view"""
    model = await svc.get(id)
    await svc.poll_status(model)
    return {"status": "success"}


class VolumeResizeRequest(BaseModel):
    """Payload for increasing a Bound PersistentVolumeClaim's storage size."""

    new_size_gib: float = Field(..., gt=0)


@K8sClusterService.model_view("DELETE", "/_volumes/{pv_name}", dependencies=[require(Delete)])
async def delete_volume_view(
    id: int,
    pv_name: str,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Delete a non-Bound, unattached PersistentVolume from the cluster."""
    model = await svc.get(id)
    try:
        return await svc.delete_volume(model=model, pv_name=pv_name)
    except VolumeInUseError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "PUT", "/_volumes/{pv_name}/resize", dependencies=[require(Update)]
)
async def resize_volume_view(
    id: int,
    pv_name: str,
    payload: VolumeResizeRequest,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Resize (increase only) a Bound PersistentVolume via its claim."""
    model = await svc.get(id)
    try:
        return await svc.resize_volume(
            model=model,
            pv_name=pv_name,
            new_size_gib=payload.new_size_gib,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "DELETE", "/_pvcs/{namespace}/{pvc_name}", dependencies=[require(Delete)]
)
async def delete_pvc_view(
    id: int,
    namespace: str,
    pvc_name: str,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Delete an unattached PersistentVolumeClaim from the cluster."""
    model = await svc.get(id)
    try:
        return await svc.delete_pvc(
            model=model,
            namespace=namespace,
            pvc_name=pvc_name,
        )
    except VolumeInUseError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "PUT", "/_pvcs/{namespace}/{pvc_name}/resize", dependencies=[require(Update)]
)
async def resize_pvc_view(
    id: int,
    namespace: str,
    pvc_name: str,
    payload: VolumeResizeRequest,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Resize (increase only) a Bound PersistentVolumeClaim."""
    model = await svc.get(id)
    try:
        return await svc.resize_pvc(
            model=model,
            namespace=namespace,
            pvc_name=pvc_name,
            new_size_gib=payload.new_size_gib,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "PUT", "/_nodes/{node_name}/labels", dependencies=[require(ConfigureNodes)]
)
async def update_node_labels_view(
    id: int,
    node_name: str,
    payload: NodeLabelsUpdateRequest,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Update labels, user-defined roles, and NVIDIA/AMD GPU provisioning labels for a node."""
    model = await svc.get(id)
    gpu_vendor = (
        payload.gpu_vendor if "gpu_vendor" in payload.model_fields_set else _UNSET
    )
    try:
        return await svc.update_node_labels(
            model=model,
            node_name=node_name,
            set_labels=payload.set_labels,
            remove_labels=payload.remove_labels,
            roles=payload.roles,
            gpu_vendor=gpu_vendor,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


class PodExecTicketRequest(BaseModel):
    """Payload for requesting a short-lived single-use pod exec WebSocket ticket."""

    container: str = Field(..., min_length=1)
    shell: str | None = Field(default="auto")


@K8sClusterService.model_view("GET", "/_pods", dependencies=[require(View)])
async def list_pods_view(
    id: int,
    namespace: str | None = None,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """List pods in the cluster, optionally filtered by namespace."""
    model = await svc.get(id)
    try:
        return await svc.list_pods(model=model, namespace=namespace)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "DELETE", "/_pods/{namespace}/{pod_name}", dependencies=[require(Delete)]
)
async def delete_pod_view(
    id: int,
    namespace: str,
    pod_name: str,
    session: AsyncSession,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
    user: User = Depends(get_current_user),
):
    """Delete a pod from the specified cluster namespace."""
    model = await svc.get(id)
    await authorize_pod_action(user, session, model, namespace, "delete")
    try:
        return await svc.delete_pod(model=model, namespace=namespace, pod_name=pod_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 403, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


@K8sClusterService.model_view(
    "GET", "/_pods/{namespace}/{pod_name}/_logs", dependencies=[require(View)]
)
async def stream_pod_logs_view(
    id: int,
    namespace: str,
    pod_name: str,
    request: Request,
    session: AsyncSession,
    container: str | None = None,
    tail_lines: int = Query(default=500, ge=1, le=5000),
    follow: bool = True,
    timestamps: bool = False,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
    user: User = Depends(get_current_user),
):
    """Stream logs for a pod container over chunked HTTP text/plain."""
    model = await svc.get(id)
    await authorize_pod_action(user, session, model, namespace, "logs")
    try:
        log_resp = await svc.open_pod_log_stream(
            model=model,
            namespace=namespace,
            pod_name=pod_name,
            container=container,
            tail_lines=tail_lines,
            follow=follow,
            timestamps=timestamps,
        )
        # Release the DB session before starting a potentially long-lived stream.
        if hasattr(session, "close"):
            await session.close()
        return StreamingResponse(
            svc.iter_pod_log_stream(
                log_resp, is_disconnected=request.is_disconnected
            ),
            media_type="text/plain; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 403, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e
    except Exception as e:
        logger.exception("Failed to open pod log stream for %s/%s: %s", namespace, pod_name, e)
        raise HTTPException(status_code=502, detail=str(e)) from e


@K8sClusterService.model_view(
    "POST",
    "/_pods/{namespace}/{pod_name}/_exec-ticket",
    dependencies=[require(Execute)],
)
async def create_pod_exec_ticket_view(
    id: int,
    namespace: str,
    pod_name: str,
    payload: PodExecTicketRequest,
    session: AsyncSession,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
    user: User = Depends(get_current_user),
):
    """Issue a short-lived single-use ticket for opening a pod exec WebSocket."""
    model = await svc.get(id)
    await authorize_pod_action(user, session, model, namespace, "exec")
    try:
        return await create_exec_ticket(
            cluster_id=model.id,
            namespace=namespace,
            pod_name=pod_name,
            container=payload.container,
            shell=payload.shell,
            user_id=getattr(user, "id", None),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


async def pod_exec_websocket_view(
    websocket: WebSocket,
    id: int,
    namespace: str,
    pod_name: str,
    session: AsyncSession,
    ticket: str = "",
):
    """Open an interactive WebSocket terminal session inside a pod container."""
    payload = await consume_exec_ticket(
        ticket, cluster_id=id, namespace=namespace, pod_name=pod_name
    )
    if not payload:
        await websocket.close(code=4401, reason="Invalid or expired exec ticket")
        return

    await websocket.accept()
    cluster = await session.get(K8sCluster, id)
    if not cluster:
        await websocket.send_json({"type": "error", "message": "Cluster not found"})
        await websocket.close(code=4404, reason="Cluster not found")
        return

    svc = K8sClusterService(request=None, session=session)
    try:
        core_v1 = svc._get_core_v1_client(cluster)
        # Release the DB session before starting the long-lived interactive exec loop.
        if hasattr(session, "close"):
            await session.close()
        await bridge_pod_exec_websocket(
            websocket,
            core_v1,
            namespace=namespace,
            pod_name=pod_name,
            container=payload["container"],
            shell=payload.get("shell"),
        )
    except ApiException as exc:
        try:
            await websocket.send_json({"type": "error", "message": exc.reason or str(exc)})
            await websocket.close(code=1011)
        except Exception:
            pass
    except Exception as exc:
        logger.debug("Pod exec WebSocket failed for %s/%s: %s", namespace, pod_name, exc)
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=1011)
        except Exception:
            pass


@K8sClusterService.model_view("GET", "/_topology", dependencies=[require(View)])
async def get_cluster_topology_view(
    id: int, svc: K8sClusterService = Depends(K8sClusterService.get_service)
):
    """Retrieve cluster rack hierarchy topology, user-defined roles, and node assignments."""
    model = await svc.get(id)
    return await svc.get_topology(model)


@K8sClusterService.model_view(
    "PUT", "/_topology", dependencies=[require(ConfigureNodes)]
)
async def update_cluster_topology_view(
    id: int,
    payload: ClusterTopologyUpdateRequest,
    svc: K8sClusterService = Depends(K8sClusterService.get_service),
):
    """Update cluster rack hierarchy topology, custom role catalog, and node assignments."""
    model = await svc.get(id)
    try:
        return await svc.update_topology(
            model=model,
            roles=payload.roles,
            presets=payload.presets,
            assignments=payload.assignments,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ApiException as e:
        status = e.status if e.status in (400, 404, 409, 422) else 502
        raise HTTPException(status_code=status, detail=e.reason or str(e)) from e


