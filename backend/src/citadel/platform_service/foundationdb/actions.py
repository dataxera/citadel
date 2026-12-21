# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.action import BaseAction
from .service import FoundationDBPlatformService


@FoundationDBPlatformService.register_action("promote")
class FoundationDBPromoteAction(BaseAction):
    """Action to promote a FoundationDB DR replica cluster to a standalone primary."""

    async def available(self) -> bool:
        """Return True only when the cluster is an active DR replica."""
        if not self.model.is_replica:
            return False
        state = await self.svc.platform_state(self.model)
        return state is not None and state.active

    async def __call__(self, **kwargs):
        """Enqueue multi-step background DR promotion to standalone primary."""
        repoint_dependents = bool(kwargs.get("repoint_dependents", True))
        dr_state = await self.svc.start_promote(
            self.model, repoint_dependents=repoint_dependents
        )
        return {"status": "accepted", "cluster": self.model.name, "dr_state": dr_state}
