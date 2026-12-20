# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi import APIRouter

from .service import K8sClusterService
from .model import K8sCluster, K8sClusterEnvironment, K8sClusterType, K8sClusterStatus
import citadel.service.k8s_cluster.views
import citadel.service.k8s_cluster.actions
import citadel.service.k8s_cluster.state
from .views import pod_exec_websocket_view

router = K8sClusterService.router()

# Mount WebSocket route on a dedicated router so HTTP-only router dependencies
# (e.g., verify_token requiring a Request object) do not run on WebSocket upgrades.
# Authentication is enforced via single-use exec tickets issued by POST /_exec-ticket.
ws_router = APIRouter()
ws_router.add_api_websocket_route(
    "/k8s_clusters/{id}/_pods/{namespace}/{pod_name}/_exec",
    pod_exec_websocket_view,
)

__all__ = [
    "K8sClusterService",
    "K8sCluster",
    "K8sClusterEnvironment",
    "K8sClusterStatus",
    "K8sClusterType",
    "router",
    "ws_router",
]
