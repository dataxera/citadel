# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.action import BaseAction

from .service import PgSqlPlatformService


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
