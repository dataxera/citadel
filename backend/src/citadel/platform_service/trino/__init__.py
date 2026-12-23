# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .service import TrinoPlatformService
from .state import TrinoState
from .model import TrinoPlatform, TrinoPlatformState

# Bind state and generate router
TrinoPlatformService.with_state()(TrinoState)
from . import views as _views  # noqa: E402, F401
router = TrinoPlatformService.router()

__all__ = ["TrinoPlatformService", "TrinoPlatform", "TrinoPlatformState", "router"]
