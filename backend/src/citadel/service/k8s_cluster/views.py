# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Literal
from fastapi import Depends, HTTPException
from kubernetes.client.rest import ApiException
from pydantic import BaseModel, Field
from citadel.fw.permission import require
from .service import K8sClusterService, VolumeInUseError, _UNSET
from .state import K8sClusterState
from .permission import ConfigureNodes, Delete, Refresh, Update, View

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


