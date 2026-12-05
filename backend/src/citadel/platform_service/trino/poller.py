# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import logging
import tempfile
from kubernetes import client, config
from citadel.fw.model import ts_now
from .model import TrinoPlatform
from .service import TrinoPlatformService

logger = logging.getLogger(__name__)


@TrinoPlatformService.register_poller()
class TrinoPoller:
    """Poller for Trino platform service."""

    def __init__(self, service: TrinoPlatformService, model: TrinoPlatform):
        self.service = service
        self.model = model

    async def poll(self):
        """Polls the status of the ArgoCD application and Kubernetes resources."""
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
            apps_v1 = client.AppsV1Api(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)

            # 1. Check ArgoCD Application Status
            try:
                argo_app = custom_api.get_namespaced_custom_object(
                    group="argoproj.io",
                    version="v1alpha1",
                    namespace="argocd",
                    plural="applications",
                    name=self.model.name,
                )
                sync_status = (
                    argo_app.get("status", {}).get("sync", {}).get("status", "Unknown")
                )
                health_status = (
                    argo_app.get("status", {})
                    .get("health", {})
                    .get("status", "Unknown")
                )

                if health_status == "Healthy":
                    status = "online"
                elif health_status in ["Progressing", "Pending"]:
                    status = "pending"
                else:
                    status = "error"

                message = f"Sync: {sync_status}, Health: {health_status}"
            except Exception as e:
                if not active:
                    status = "offline"
                    message = "Decommissioned"
                else:
                    status = "error"
                    message = f"Cluster is unreachable: {str(e)}"
                return status, message, {}, [], []

            # 2. Fetch Pod Status
            try:
                pods = core_v1.list_namespaced_pod(
                    namespace=namespace,
                    label_selector=f"app.kubernetes.io/instance={self.model.name}",
                )
                ready_pods = sum(
                    1
                    for p in pods.items
                    if p.status.phase == "Running"
                    and any(c.ready for c in (p.status.container_statuses or []))
                )
                expected_pods = 1 + self.model.replica_count
                if status == "online" and ready_pods < expected_pods:
                    status = "pending"
                message += f" | Pods: {ready_pods}/{expected_pods}"
            except Exception as e:
                logger.error(f"Failed to fetch pods for {self.model.name}: {e}")
                if status == "online":
                    status = "pending"

            # 3. Fetch NodePorts
            node_ports = []
            try:
                services = core_v1.list_namespaced_service(namespace=namespace)
                for svc in services.items:
                    if svc.metadata.name.startswith(self.model.name):
                        if svc.spec.type == "NodePort":
                            for port in svc.spec.ports:
                                node_ports.append(
                                    {
                                        "name": svc.metadata.name,
                                        "port": port.port,
                                        "node_port": port.node_port,
                                    }
                                )
            except Exception as e:
                logger.error(f"Failed to fetch services for {self.model.name}: {e}")

            # 3b. Fetch LoadBalancer IPs if enabled
            load_balancer_ips = []
            if getattr(self.model, "enable_loadbalancer", False):
                try:
                    lb_svc = core_v1.read_namespaced_service(
                        name=f"{self.model.name}-lb",
                        namespace=namespace,
                    )
                    if (
                        lb_svc.spec
                        and lb_svc.spec.type == "LoadBalancer"
                        and lb_svc.status
                        and lb_svc.status.load_balancer
                        and lb_svc.status.load_balancer.ingress
                    ):
                        for ing in lb_svc.status.load_balancer.ingress:
                            if ing.ip:
                                load_balancer_ips.append(ing.ip)
                            elif ing.hostname:
                                load_balancer_ips.append(ing.hostname)
                except Exception as e:
                    logger.debug(
                        f"LoadBalancer service {self.model.name}-lb not ready or not found: {e}"
                    )

            # 4. Fetch Nodes for IP info
            cluster_nodes = []
            try:
                nodes = core_v1.list_node()
                for node in nodes.items:
                    node_info = {"hostname": "unknown", "ipv4": None, "ipv6": None}
                    for addr in node.status.addresses:
                        if addr.type == "Hostname":
                            node_info["hostname"] = addr.address
                        elif addr.type == "InternalIP":
                            if ":" in addr.address:
                                node_info["ipv6"] = addr.address
                            else:
                                node_info["ipv4"] = addr.address
                    cluster_nodes.append(node_info)
            except Exception as e:
                logger.error(f"Failed to fetch nodes: {e}")

            argo_status = argo_app.get("status", {})
            argo_status["load_balancer_ips"] = load_balancer_ips

            return (
                status,
                message,
                argo_status,
                node_ports,
                cluster_nodes,
            )

        status, message, extra_data, node_ports, cluster_nodes = (
            await asyncio.to_thread(_poll, is_active)
        )

        state = await self.service.platform_state(self.model)
        if not state:
            state = self.service.state_model(platform_id=self.model.id)
            self.service.session.add(state)

        if not state.active:
            state.status = "offline"
            state.message = "Decommissioned"
            await self.service.session.flush()
            return

        if status == "error":
            state.status = status
            state.message = message
            state.last_heartbeat = ts_now()
            await self.service.session.flush()
            return

        state.status = status
        state.message = message
        project = await self.service.project(self.model)
        if extra_data is None:
            extra_data = {}
        extra_data["namespace"] = namespace
        extra_data["preferred_catalog"] = await self.service.get_preferred_catalog(self.model)
        extra_data["ingress_domain"] = project.ingress_domain
        state.extra_data = extra_data
        state.node_ports = node_ports
        state.cluster_nodes = cluster_nodes

        # Derive URIs
        lb_ips = extra_data.get("load_balancer_ips", [])
        if status == "online":
            if project.ingress_domain:
                state.trino_uri = f"https://{self.model.name}.{project.ingress_domain}"
            elif lb_ips:
                state.trino_uri = f"https://{lb_ips[0]}:8443"
            elif cluster_nodes:
                trino_np = next(
                    (
                        np
                        for np in node_ports
                        if np["name"] == f"{self.model.name}-https-nodeport"
                    ),
                    None,
                )
                scheme = "https"
                if trino_np:
                    state.trino_uri = (
                        f"{scheme}://{cluster_nodes[0]['ipv4']}:{trino_np['node_port']}"
                    )
                else:
                    port = 8443
                    state.trino_uri = (
                        f"{scheme}://{self.model.name}.{namespace}.svc.cluster.local:{port}"
                    )

        state.last_heartbeat = ts_now()
