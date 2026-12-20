# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.crypto import decrypt_password
from citadel.platform_service.base import DefaultPlatformState


class FoundationDBState(DefaultPlatformState):
    """Custom state representation for FoundationDB platform."""

    async def get(self):
        """Return FoundationDB state with decrypted connection string."""
        state_dict = await super().get()
        if not state_dict:
            return {}

        state = await self.svc.platform_state(self.model)
        if state and state.connection_string:
            try:
                state_dict["connection_string"] = decrypt_password(state.connection_string)
            except Exception:
                pass
        return state_dict

    async def clear(self):
        """Clear FoundationDB connection and ConfigMap metadata on decommission."""
        state = await self.svc.platform_state(self.model)
        if state:
            state.config_map_name = None
            state.namespace = None
            state.connection_string = None
        await super().clear()
