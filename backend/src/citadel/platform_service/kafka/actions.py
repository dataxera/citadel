# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.action import BaseAction

from .service import KafkaPlatformService


@KafkaPlatformService.register_action("promote")
class KafkaPromoteAction(BaseAction):
    """Action to promote a Kafka DR replica cluster to a standalone primary."""

    async def available(self) -> bool:
        """Only available for active Kafka DR replica clusters."""
        if not self.model.is_replica:
            return False
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active

    async def __call__(self, **kwargs):
        """Enqueue multi-step background DR promotion to standalone primary."""
        reconfigure = bool(kwargs.get("reconfigure_source_as_replica", True))
        dr_state = await self.svc.start_promote(
            self.model, reconfigure_source_as_replica=reconfigure
        )
        return {"status": "accepted", "cluster": self.model.name, "dr_state": dr_state}
