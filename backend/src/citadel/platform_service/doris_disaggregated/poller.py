# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import logging
import tempfile
from kubernetes import client, config
from citadel.crypto import decrypt_password
from citadel.fw.model import ts_now
from citadel.platform_service.base import evaluate_argocd_app_status
from .model import DorisDisaggregatedPlatform
from .service import DorisDisaggregatedPlatformService

logger = logging.getLogger(__name__)


@DorisDisaggregatedPlatformService.register_poller()
class DorisDisaggregatedPoller:
    """Poller for Apache Doris (Disaggregated) platform service."""

    def __init__(
        self,
        service: DorisDisaggregatedPlatformService,
        model: DorisDisaggregatedPlatform,
    ):
        """Initialize poller with service instance and target model."""
        self.service = service
        self.model = model

    async def poll(self):
        """Poll cluster status via ArgoCD, pods, LoadBalancer, and DorisDisaggregatedCluster CR."""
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
                    status = "offline"
                    message = "Decommissioned"
                else:
                    status = "error"
                    message = f"Cluster is unreachable: {str(e)}"
                return status, message, {}, [], []

            try:
                pods = core_v1.list_namespaced_pod(namespace=namespace)
                fe_pods = [
                    p for p in pods.items if p.metadata.name.startswith(f"{self.model.name}-fe")
                ]
                ms_pods = [
                    p for p in pods.items if p.metadata.name.startswith(f"{self.model.name}-ms")
                ]
                cg_pods = [
                    p
                    for p in pods.items
                    if p.metadata.name.startswith(
                        f"{self.model.name}-{self.model.compute_group_name}"
                    )
                ]

                def _count_ready(items):
                    return sum(
                        1
                        for p in items
                        if p.status.phase == "Running"
                        and any(c.ready for c in (p.status.container_statuses or []))
                    )

                fe_ready = _count_ready(fe_pods)
                ms_ready = _count_ready(ms_pods)
                cg_ready = _count_ready(cg_pods)

                if status == "online" and (
                    fe_ready < self.model.fe_replicas
                    or ms_ready < self.model.ms_replicas
                    or cg_ready < self.model.be_replicas
                ):
                    status = "pending"

                message += (
                    f" | Pods: FE {fe_ready}/{self.model.fe_replicas}, "
                    f"MS {ms_ready}/{self.model.ms_replicas}, "
                    f"CG {cg_ready}/{self.model.be_replicas}"
                )
            except Exception as e:
                logger.error(f"Failed to fetch pods for {self.model.name}: {e}")
                if status == "online":
                    status = "pending"

            node_ports = []
            load_balancer_ips = []
            try:
                lb_svc = core_v1.read_namespaced_service(
                    name=f"{self.model.name}-mysql-lb",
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
                    f"LoadBalancer service {self.model.name}-mysql-lb not ready or not found: {e}"
                )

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

            argo_status = argo_app.get("status", {}) or {}
            argo_status["load_balancer_ips"] = load_balancer_ips

            try:
                ddc = custom_api.get_namespaced_custom_object(
                    group="disaggregated.cluster.doris.com",
                    version="v1",
                    namespace=namespace,
                    plural="dorisdisaggregatedclusters",
                    name=self.model.name,
                )
                cluster_id = (
                    ((ddc or {}).get("status") or {}).get("feStatus") or {}
                ).get("clusterId")
                if cluster_id:
                    argo_status["cloud_instance_id"] = str(cluster_id)
            except Exception as e:
                logger.debug(
                    f"Could not read DorisDisaggregatedCluster status.feStatus.clusterId for {self.model.name}: {e}"
                )

            return status, message, argo_status, node_ports, cluster_nodes

        status, message, extra_data, node_ports, cluster_nodes = await asyncio.to_thread(
            _poll, is_active
        )

        state, should_write = await self.service.refresh_state_before_poll_write(self.model)
        if not should_write:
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
        extra_data["ingress_domain"] = project.ingress_domain
        cloud_instance_id = extra_data.get("cloud_instance_id")
        if cloud_instance_id and not self.model.cloud_instance_id:
            self.model.cloud_instance_id = str(cloud_instance_id)
            self.service.session.add(self.model)
        state.extra_data = extra_data
        state.node_ports = node_ports
        state.cluster_nodes = cluster_nodes

        admin_pass = self.model.admin_password
        if admin_pass:
            try:
                admin_pass = decrypt_password(admin_pass)
            except Exception:
                admin_pass = self.model.admin_password

        if status == "online":
            fe_svc = DorisDisaggregatedPlatformService.fe_service_name(self.model)
            lb_ips = extra_data.get("load_balancer_ips", [])
            if lb_ips:
                state.query_uri = f"mysql://root:{admin_pass}@{lb_ips[0]}:3306"
            else:
                state.query_uri = (
                    f"mysql://root:{admin_pass}@{fe_svc}.{namespace}.svc.cluster.local:9030"
                )
            if project.ingress_domain:
                state.fe_http_uri = f"https://{self.model.name}.{project.ingress_domain}"
            else:
                state.fe_http_uri = f"http://{fe_svc}.{namespace}.svc.cluster.local:8030"

        state.admin_user = "root"
        state.admin_password = admin_pass
        state.operator_user = "doris_operator"
        state.last_heartbeat = ts_now()
        await self.service.session.flush()
