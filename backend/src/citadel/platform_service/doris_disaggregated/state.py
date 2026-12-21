# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.crypto import decrypt_password
from citadel.platform_service.base import DefaultPlatformState


class DorisDisaggregatedState(DefaultPlatformState):
    """Custom state representation for Apache Doris (Disaggregated) platform."""

    async def get(self) -> dict:
        """Return runtime state and connection details including cloud_instance_id."""
        state_dict = await super().get()
        if not state_dict:
            return {}

        state_dict["db_user"] = "root"
        state_dict["admin_user"] = "root"

        admin_pass = self.model.admin_password
        if admin_pass:
            try:
                admin_pass = decrypt_password(admin_pass)
            except Exception:
                admin_pass = self.model.admin_password

        state_dict["db_pass"] = admin_pass
        state_dict["admin_password"] = admin_pass
        state_dict["operator_user"] = "doris_operator"
        state_dict["cloud_instance_id"] = (
            self.model.cloud_instance_id
            or (state_dict.get("extra_data") or {}).get("cloud_instance_id")
        )
        return state_dict

    async def clear(self):
        """Clear Doris (Disaggregated) query endpoints and credentials."""
        state = await self.svc.platform_state(self.model)
        if state:
            state.query_uri = None
            state.fe_http_uri = None
            state.admin_user = None
            state.admin_password = None
            state.operator_user = None
            state.operator_password = None
        await super().clear()
