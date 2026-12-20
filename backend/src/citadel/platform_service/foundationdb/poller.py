# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import logging
import tempfile
from kubernetes import client, config
from citadel.crypto import encrypt_password
from citadel.fw.model import ts_now
from citadel.platform_service.base import evaluate_argocd_app_status
from .model import FoundationDBPlatform
from .service import FoundationDBPlatformService

logger = logging.getLogger(__name__)


@FoundationDBPlatformService.register_poller()
class FoundationDBPoller:
    """Poller for FoundationDB platform service."""

    def __init__(self, service: FoundationDBPlatformService, model: FoundationDBPlatform):
        self.service = service
        self.model = model

    async def poll(self):
        """Poll ArgoCD application and FoundationDBCluster status."""
        kubeconfig = await self.service.kubeconfig(self.model)
        namespace = await self.service._resolve_namespace(self.model)
        state = await self.service.platform_state(self.model)
        is_active = state.active if state else True

        def _poll(active: bool):
            if kubeconfig is None:
                config.load_incluster_config()
                k8s_client = client.ApiClient()
            else:
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(kubeconfig)
                    kf.flush()
                    k8s_client = config.new_client_from_config(config_file=kf.name)
            k8s_client.configuration.request_timeout = 10

            custom_api = client.CustomObjectsApi(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)

            try:
                argo_app = custom_api.get_namespaced_custom_object(
                    group="argoproj.io",
                    version="v1alpha1",
                    namespace="argocd",
                    plural="applications",
                    name=self.model.name,
                )
                status, message = evaluate_argocd_app_status(argo_app)
            except Exception as e:
                if not active:
                    return "offline", "Decommissioned", {}, None
                return "error", f"Cluster is unreachable: {str(e)}", {}, None

            conn_str = None
            try:
                fdb_cr = custom_api.get_namespaced_custom_object(
                    group="apps.foundationdb.org",
                    version="v1beta2",
                    namespace=namespace,
                    plural="foundationdbclusters",
                    name=self.model.name,
                )
                fdb_status = fdb_cr.get("status", {}) or {}
                fdb_healthy = fdb_status.get("health", {}).get("healthy", False)
                desired = fdb_status.get("desiredProcessGroups") or len(
                    fdb_status.get("processGroups") or []
                )
                reconciled = fdb_status.get("reconciledProcessGroups", 0)
                conn_str = fdb_status.get("connectionString")
                if status == "online" and (not fdb_healthy or desired == 0 or reconciled < desired):
                    status = "pending"
                message += f" | ProcessGroups: {reconciled}/{desired}"
            except Exception as e:
                logger.debug(f"Could not read FoundationDBCluster {self.model.name}: {e}")
                try:
                    pods = core_v1.list_namespaced_pod(namespace=namespace)
                    fdb_pods = [
                        p for p in pods.items
                        if p.metadata.name.startswith(f"{self.model.name}-")
                        and "fdb-operator" not in p.metadata.name
                    ]
                    ready_count = sum(
                        1 for p in fdb_pods
                        if p.status.phase == "Running"
                        and any(c.ready for c in (p.status.container_statuses or []))
                    )
                    if status == "online" and ready_count == 0:
                        status = "pending"
                    message += f" | Pods: {ready_count}/{len(fdb_pods)}"
                except Exception as pod_err:
                    logger.error(f"Failed to fetch FDB pods for {self.model.name}: {pod_err}")
                    if status == "online":
                        status = "pending"

            extra = argo_app.get("status", {}) or {}
            if self.model.restore_backup_name:
                try:
                    restore_cr = custom_api.get_namespaced_custom_object(
                        group="apps.foundationdb.org",
                        version="v1beta2",
                        namespace=namespace,
                        plural="foundationdbrestores",
                        name=f"{self.model.name}-restore",
                    )
                    restore_status = restore_cr.get("status") or {}
                    restore_state = restore_status.get("state") or (
                        "Running" if restore_status.get("running") else "Pending"
                    )
                    extra["restore_state"] = restore_state
                    message += f" | Restore: {restore_state}"
                except Exception as restore_err:
                    logger.debug(
                        f"Could not read FoundationDBRestore {self.model.name}-restore: {restore_err}"
                    )
            return status, message, extra, conn_str

        status, message, extra_data, conn_str = await asyncio.to_thread(_poll, is_active)

        state, should_write = await self.service.refresh_state_before_poll_write(self.model)
        if not should_write:
            return

        state.status = status
        state.message = message
        merged_extra = dict(extra_data or {})
        if isinstance(state.extra_data, dict) and "dr_state" in state.extra_data:
            merged_extra["dr_state"] = state.extra_data["dr_state"]
        state.extra_data = merged_extra
        state.namespace = namespace
        state.config_map_name = f"{self.model.name}-config"
        if conn_str:
            state.connection_string = encrypt_password(conn_str)
        state.last_heartbeat = ts_now()
        await self.service.session.flush()
