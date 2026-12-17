# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import tempfile
import logging
from datetime import datetime, timezone
from kubernetes import client, config
from citadel.fw.action import BaseAction

from .service import PgSqlPlatformService

logger = logging.getLogger(__name__)


@PgSqlPlatformService.register_action("backup")
class PgSqlBackupAction(BaseAction):
    """Action to trigger a CNPG backup."""

    async def available(self) -> bool:
        """Only available for active non-replica platforms."""
        if self.model.is_replica:
            return False
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active

    async def __call__(self, **kwargs):
        """Creates a Backup custom resource in Kubernetes."""
        kubeconfig = await self.svc.kubeconfig(self.model)
        namespace = await self.svc._resolve_namespace(self.model)

        def _create_backup():
            if kubeconfig is None:
                config.load_incluster_config()
                k8s_client = client.ApiClient()
            else:
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(kubeconfig)
                    kf.flush()
                    k8s_client = config.new_client_from_config(config_file=kf.name)

            custom_api = client.CustomObjectsApi(k8s_client)

            timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%d-%H%M%S")
            backup_name = f"backup-{timestamp}"

            backup_body = {
                "apiVersion": "postgresql.cnpg.io/v1",
                "kind": "Backup",
                "metadata": {"name": backup_name, "namespace": namespace},
                "spec": {
                    "method": "barmanObjectStore",
                    "cluster": {"name": self.model.name},
                },
            }

            try:
                custom_api.create_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=namespace,
                    plural="backups",
                    body=backup_body,
                )
                logger.info(
                    f"Triggered backup {backup_name} for cluster {self.model.name}"
                )
                return {"status": "success", "backup_name": backup_name}
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to trigger backup: {e}")
                raise RuntimeError(f"Failed to trigger backup: {e.reason}")

        return await asyncio.to_thread(_create_backup)


@PgSqlPlatformService.register_action("promote")
class PgSqlPromoteAction(BaseAction):
    """Action to promote a DR replica cluster to a standalone read-write primary."""

    async def available(self) -> bool:
        """Only available for active DR replica platforms."""
        if not self.model.is_replica:
            return False
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active

    async def __call__(self, **kwargs):
        """Enqueue multi-step background DR promotion to standalone primary."""
        dr_state = await self.svc.start_promote(self.model)
        return {"status": "accepted", "cluster": self.model.name, "dr_state": dr_state}


@PgSqlPlatformService.register_action("stop_cluster")
class PgSqlStopClusterAction(BaseAction):
    """Action to stop (hibernate) a PostgreSQL cluster without decommissioning."""

    async def available(self) -> bool:
        """Available for active, currently running clusters."""
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active and not self.model.is_stopped

    async def __call__(self, **kwargs):
        """Stop the PostgreSQL cluster via CNPG hibernation."""
        return await self.svc.stop_cluster(self.model)


@PgSqlPlatformService.register_action("start_cluster")
class PgSqlStartClusterAction(BaseAction):
    """Action to start (unhibernate) a stopped PostgreSQL cluster."""

    async def available(self) -> bool:
        """Available for active, currently stopped clusters."""
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active and self.model.is_stopped

    async def __call__(self, **kwargs):
        """Start the PostgreSQL cluster by clearing CNPG hibernation."""
        return await self.svc.start_cluster(self.model)
