# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .model import CustomAppPlatform, CustomAppPlatformState, LoadBalancerPortMapping
from .service import CustomAppPlatformService
from .state import CustomAppState
from .poller import CustomAppPoller

# Bind state and generate router
CustomAppPlatformService.with_state()(CustomAppState)
router = CustomAppPlatformService.router()

__all__ = [
    "CustomAppPlatform",
    "CustomAppPlatformState",
    "CustomAppPlatformService",
    "CustomAppState",
    "CustomAppPoller",
    "LoadBalancerPortMapping",
    "router",
]
