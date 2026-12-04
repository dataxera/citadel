# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.platform_service.base import DefaultPlatformState


class CustomAppState(DefaultPlatformState):
    """State handler for Custom App."""

    async def clear(self) -> None:
        """Clear Custom App URI and LoadBalancer IPs."""
        state = await self.svc.platform_state(self.model)
        if state:
            state.app_uri = None
            state.load_balancer_ips = []
        await super().clear()
