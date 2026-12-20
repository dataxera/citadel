# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .service import FoundationDBPlatformService
from .state import FoundationDBState
from .model import FoundationDBPlatform, FoundationDBPlatformState
from . import actions as _actions  # noqa: F401 - register custom DR actions
from . import views as _views  # noqa: F401 - register custom backup/restore/DR views

# Bind state and generate router
FoundationDBPlatformService.with_state()(FoundationDBState)
router = FoundationDBPlatformService.router()

# Register the poller class
from .poller import FoundationDBPoller

__all__ = [
    "FoundationDBPlatformService",
    "FoundationDBPlatform",
    "FoundationDBPlatformState",
    "FoundationDBPoller",
    "router",
]
