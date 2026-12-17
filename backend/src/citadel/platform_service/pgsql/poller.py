# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
import logging
import tempfile
from kubernetes import client, config
from citadel.crypto import encrypt_password
from citadel.fw.model import ts_now
from .model import PgSqlPlatform, PgSqlPlatformState
from .service import PgSqlPlatformService

logger = logging.getLogger(__name__)


@PgSqlPlatformService.register_poller()
class PgSQLPoller:
    """Poller for PgSQL platform service."""

    def __init__(self, service: PgSqlPlatformService, model: PgSqlPlatform):
        self.service = service
        self.model = model

    async def poll(self):
        """Poll the status of the CNPG cluster."""
        kubeconfig = await self.service.kubeconfig(self.model)
        namespace = await self.service._resolve_namespace(self.model)

        state = await self.service.platform_state(self.model)
        if not state:
            return
        if not state.active:
            state.status = "offline"
            state.message = "Decommissioned"
            await self.service.session.flush()
            return
        is_active = state.active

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

            # 1. Fetch CNPG Cluster status
            try:
                cluster = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="clusters",
                    name=f"{self.model.name}",
                )
                status_data = cluster.get("status", {})
                annotations = (cluster.get("metadata") or {}).get("annotations") or {}
                phase = status_data.get("phase", "unknown")
                instances = status_data.get("instances", 0)
                ready_instances = status_data.get("readyInstances", 0)

                if (
                    self.model.is_stopped
                    or annotations.get("cnpg.io/hibernation") == "on"
                    or phase == "Cluster in hibernation"
                ):
                    status = "stopped"
                    message = "Stopped (hibernated)"
                else:
                    status = "online" if phase == "Cluster in healthy state" else "pending"
                    if status == "online" and ready_instances < self.model.instances:
                        status = "pending"
                    if phase == "Degraded":
                        status = "error"

                    message = f"Phase: {phase}, Instances: {ready_instances}/{instances}"
            except client.exceptions.ApiException as e:
                if e.status == 404:
                    if not active:
                        status = "offline"
                        message = "Cluster is stopped"
                    else:
                        # Cluster object doesn't exist yet, but maybe ArgoCD Application does
                        try:
                            custom_api.get_namespaced_custom_object(
                                group="argoproj.io",
                                version="v1alpha1",
                                namespace="argocd",
                                plural="applications",
                                name=self.model.name,
                            )
                            status = "pending"
                            message = "Provisioning resources"
                        except Exception:
                            status = "error"
                            message = f"Cluster is unreachable: {str(e)}"
                            return status, message, {}, [], [], {}
                else:
                    status = "error"
                    message = f"Cluster is unreachable: {str(e)}"
                    return status, message, {}, [], [], {}
                status_data = {}
            except Exception as e:
                status = "error"
                message = f"Cluster is unreachable: {str(e)}"
                return status, message, {}, [], [], {}

            # 2. NodePorts are intentionally disabled; fetch LoadBalancer IPs if enabled
            node_ports = []
            load_balancer_ips = []
            if self.model.enable_loadbalancer:
                try:
                    lb_svc = core_v1.read_namespaced_service(
                        name=f"{self.model.name}-pgbouncer-lb",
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
                        f"LoadBalancer service {self.model.name}-pgbouncer-lb not ready or not found: {e}"
                    )

            # 3. Fetch Cluster Nodes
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

            # 4. Fetch DB Credentials from Secret
            db_credentials = {}
            try:
                secret_name = f"{self.model.name}-app"
                secret = core_v1.read_namespaced_secret(
                    name=secret_name, namespace=namespace
                )
                if secret.data:
                    db_credentials["db_user"] = base64.b64decode(
                        secret.data.get("username", "")
                    ).decode("utf-8")
                    db_credentials["db_name"] = base64.b64decode(
                        secret.data.get("dbname", "")
                    ).decode("utf-8")
                    db_credentials["db_ca_crt"] = base64.b64decode(
                        secret.data.get("ca.crt", "")
                    ).decode("utf-8")

                    password_raw = base64.b64decode(
                        secret.data.get("password", "")
                    ).decode("utf-8")
                    if password_raw:
                        db_credentials["db_pass"] = encrypt_password(password_raw)
            except Exception as e:
                if self.model.is_replica or self.model.promoted_from_id:
                    logger.debug(
                        f"Secret {self.model.name}-app not present on replica/promoted cluster: {e}"
                    )
                else:
                    logger.error(f"Failed to fetch secret {self.model.name}-app: {e}")

            # Try to fetch CA cert from -ca secret if still missing
            if not db_credentials.get("db_ca_crt"):
                try:
                    ca_secret_name = f"{self.model.name}-ca"
                    ca_secret = core_v1.read_namespaced_secret(
                        name=ca_secret_name, namespace=namespace
                    )
                    if ca_secret.data and "ca.crt" in ca_secret.data:
                        db_credentials["db_ca_crt"] = base64.b64decode(
                            ca_secret.data["ca.crt"]
                        ).decode("utf-8")
                except Exception as e:
                    logger.debug(f"Failed to fetch secret {self.model.name}-ca: {e}")

            # Try to fetch CA cert from -tls secret if still missing
            if not db_credentials.get("db_ca_crt"):
                try:
                    tls_secret_name = f"{self.model.name}-tls"
                    tls_secret = core_v1.read_namespaced_secret(
                        name=tls_secret_name, namespace=namespace
                    )
                    if tls_secret.data and "ca.crt" in tls_secret.data:
                        db_credentials["db_ca_crt"] = base64.b64decode(
                            tls_secret.data["ca.crt"]
                        ).decode("utf-8")
                except Exception as e:
                    logger.debug(f"Failed to fetch secret {self.model.name}-tls: {e}")

            status_data["load_balancer_ips"] = load_balancer_ips

            return (
                status,
                message,
                status_data,
                node_ports,
                cluster_nodes,
                db_credentials,
            )

        status, message, extra_data, node_ports, cluster_nodes, db_credentials = (
            await asyncio.to_thread(_poll, is_active)
        )

        # Update state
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
        if extra_data is None:
            extra_data = {}
        extra_data["namespace"] = namespace
        pooler_suffix = "ro" if (self.model.is_replica and self.model.instances > 1) else "rw"
        extra_data["pgbouncer_host"] = (
            f"{self.model.name}-pooler-{pooler_suffix}.{namespace}.svc.cluster.local"
        )
        extra_data["is_replica"] = self.model.is_replica
        extra_data["replication_mode"] = self.model.replication_mode
        extra_data["replica_source_id"] = self.model.replica_source_id
        if isinstance(state.extra_data, dict) and "dr_state" in state.extra_data:
            extra_data["dr_state"] = state.extra_data["dr_state"]
        state.extra_data = extra_data
        state.node_ports = node_ports
        state.cluster_nodes = cluster_nodes

        if db_credentials:
            if db_credentials.get("db_user") is not None:
                state.db_user = db_credentials.get("db_user")
            if db_credentials.get("db_pass") is not None:
                state.db_pass = db_credentials.get("db_pass")
            if db_credentials.get("db_name") is not None:
                state.db_name = db_credentials.get("db_name")
            if db_credentials.get("db_ca_crt") is not None:
                state.db_ca_crt = db_credentials.get("db_ca_crt")

        # Replica / promoted clusters inherit roles and DBs from their source primary
        # rather than running initdb, so <name>-app secret does not exist in K8s.
        source_id = self.model.replica_source_id or self.model.promoted_from_id
        if source_id and (not state.db_user or not state.db_pass or not state.db_name):
            try:
                source_model = await self.service.get(source_id)
                source_state = await self.service.platform_state(source_model)
                if source_state:
                    if not state.db_user and source_state.db_user:
                        state.db_user = source_state.db_user
                    if not state.db_pass and source_state.db_pass:
                        state.db_pass = source_state.db_pass
                    if not state.db_name and source_state.db_name:
                        state.db_name = source_state.db_name
            except Exception as exc:
                logger.debug(
                    f"Could not inherit credentials from source cluster {source_id}: {exc}"
                )

        state.last_heartbeat = ts_now()
