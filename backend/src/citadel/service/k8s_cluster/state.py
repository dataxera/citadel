# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import select
from citadel.crypto import decrypt_password
from citadel.fw.state import BaseState
from citadel.service.stack.model import Stack
from .model import K8sClusterStatus


class K8sClusterState(BaseState):
    """
    Cluster state provides an overview of cluster health.
    """

    async def get(self):
        # Get cluster status
        stmt_status = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result_status = await self.svc.session.exec(stmt_status)
        status_model = result_status.one_or_none()

        status_data = {}
        if status_model:
            status_data = status_model.model_dump(
                exclude={"id", "k8s_cluster_id", "last_update"}
            )
            status_data["last_update"] = status_model.last_update.isoformat()
            integrations = status_data.get("integrations_status")
            if isinstance(integrations, dict):
                envoy_info = integrations.get("envoy_gateway")
                if isinstance(envoy_info, dict):
                    status_data["load_balancer_ips"] = list(
                        envoy_info.get("load_balancer_ips") or []
                    )
                    if envoy_info.get("effective_domain"):
                        status_data["effective_domain"] = envoy_info["effective_domain"]
                argocd_info = integrations.get("argocd")
                if isinstance(argocd_info, dict) and argocd_info.get("initial_admin_password"):
                    argocd_copy = dict(argocd_info)
                    try:
                        argocd_copy["initial_admin_password"] = decrypt_password(
                            argocd_copy["initial_admin_password"]
                        )
                    except Exception:
                        pass
                    status_data["integrations_status"] = {
                        **integrations,
                        "argocd": argocd_copy,
                    }

        from .actions import get_cluster_integrations_for_stack

        stack = None
        if getattr(self.model, "stack_id", None):
            stack = await self.svc.session.get(Stack, self.model.stack_id)

        status_data["supported_cluster_integrations"] = [
            key for key, _, _ in get_cluster_integrations_for_stack(stack)
        ]

        if stack:
            supported_versions = list(stack.supported_k8s_versions or [])
            k8s_ver = status_model.k8s_version if status_model else None
            compatible = stack.is_k8s_version_compatible(k8s_ver)
            compat_msg = None
            if not compatible:
                compat_msg = (
                    f"Cluster Kubernetes version {k8s_ver} is not compatible with "
                    f"stack '{stack.title or stack.name}' (supported: {', '.join(supported_versions)})"
                )
            status_data["stack_name"] = stack.name
            status_data["stack_title"] = stack.title
            status_data["stack_version"] = stack.version
            status_data["stack_supported_k8s_versions"] = supported_versions
            status_data["stack_k8s_compatible"] = compatible
            status_data["stack_k8s_compatibility_message"] = compat_msg

        return status_data
